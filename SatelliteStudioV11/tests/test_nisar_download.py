"""Requests redirect regression tests; no network or real credentials."""
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlparse

import requests
import h5py
from satellite_studio_v4.input.download import Download


def product_bytes(kind='GUNW'):
    stream = BytesIO()
    with h5py.File(stream, 'w') as h:
        h['/science/LSAR/identification/productType'] = kind.encode()
        h.create_group('/science/LSAR/' + kind)
    return stream.getvalue()


class NISARDownloadTests(unittest.TestCase):
    def exercise(self, hops=(), initial='https://nisar.asf.earthdatacloud.nasa.gov/product.h5',
                 *, payload=None, existing=None, **options):
        sent=[]
        if payload is None: payload=product_bytes()
        def fake_send(adapter,request,**kwargs):
            sent.append(dict(url=request.url,authorized='Authorization' in request.headers))
            response=requests.Response();response.request=request;response.url=request.url
            response.raw=BytesIO(payload);response._content=payload;response._content_consumed=True
            if len(sent)<=len(hops):
                response.status_code=302;response.headers['Location']=hops[len(sent)-1]
            else:
                response.status_code=200;response.headers['Content-Length']=str(len(payload))
            return response
        with tempfile.TemporaryDirectory() as temp,patch('requests.adapters.HTTPAdapter.send',fake_send):
            target=Path(temp)/'product.h5'
            if existing is not None: target.write_bytes(existing)
            item=Download(initial,target,'fake_username','fake_password',**options)
            item.run()
            result=dict(sent=sent,state=item.state(),target_exists=target.exists(),
                        partials=list(Path(temp).glob('*.part')),reason=item.reason,auth=item.auth,
                        saved=item.saved_path.read_bytes() if item.saved_path.exists() else None,
                        original=target.read_bytes() if target.exists() else None)
        return result

    def test_header_only_catalog_length_and_wrong_product_rejected(self):
        for options in ({'payload':b'\x89HDF\r\n\x1a\n'}, {'expected_size':27}, {'expected_kind':'SME2'}):
            with self.subTest(options=options):
                result=self.exercise(**options)
                self.assertEqual(result['state'],Download.DownloadState.DownloadInterrupted)
                self.assertFalse(result['target_exists'])
                self.assertEqual(result['partials'],[])

    def test_damaged_existing_file_preserved_and_replacement_verified(self):
        old=b'\x89HDF\r\n\x1a\n'
        data=product_bytes('SME2')
        result=self.exercise(payload=data,existing=old,expected_size=len(data),expected_kind='SME2')
        self.assertEqual(result['state'],Download.DownloadState.DownloadCompleted)
        self.assertEqual(result['original'],old)
        self.assertEqual(result['saved'],data)
        result=self.exercise(existing=data,expected_kind='SME2')
        self.assertEqual(result['sent'],[])
        self.assertEqual(result['saved'],data)

    def test_valid_https_earthdata_and_data_redirects(self):
        result=self.exercise(['https://urs.earthdata.nasa.gov/oauth/authorize',
                              'https://nisar.asf.earthdatacloud.nasa.gov:443/product.h5'])
        self.assertEqual(result['state'],Download.DownloadState.DownloadCompleted)
        self.assertEqual([r['authorized'] for r in result['sent']],[False,True,False])
        self.assertTrue(result['target_exists']);self.assertEqual(result['partials'],[])
        self.assertIsNone(result['auth'])

    def test_http_earthdata_downgrade_rejected_before_transport(self):
        result=self.exercise(['http://urs.earthdata.nasa.gov/oauth/authorize'])
        self.assertEqual(result['state'],Download.DownloadState.DownloadInterrupted)
        self.assertEqual(len(result['sent']),1)
        self.assertFalse(result['target_exists']);self.assertEqual(result['partials'],[])

    def test_nondefault_port_and_userinfo_rejected_before_transport(self):
        for bad in ['https://urs.earthdata.nasa.gov:8443/login',
                    'https://user@urs.earthdata.nasa.gov/login',
                    'https://:password@urs.earthdata.nasa.gov/login',
                    'https://@urs.earthdata.nasa.gov/login',
                    'https://data.invalid:invalid/product.h5']:
            with self.subTest(url=bad):
                result=self.exercise([bad])
                self.assertEqual(result['state'],Download.DownloadState.DownloadInterrupted)
                self.assertEqual(len(result['sent']),1)
                self.assertFalse(result['target_exists'])

    def test_initial_unsafe_url_never_reaches_transport(self):
        for bad in ['http://nisar.asf.earthdatacloud.nasa.gov/product.h5',
                    'https://nisar.asf.earthdatacloud.nasa.gov:8443/product.h5',
                    'https://user:password@nisar.asf.earthdatacloud.nasa.gov/product.h5']:
            with self.subTest(url=bad):
                result=self.exercise(initial=bad)
                self.assertEqual(result['state'],Download.DownloadState.DownloadInterrupted)
                self.assertEqual(result['sent'],[])
                self.assertFalse(result['target_exists'])

    def test_external_https_distribution_host_receives_no_auth(self):
        result=self.exercise(['https://urs.earthdata.nasa.gov/login',
                              'https://distribution.invalid/file.h5'])
        self.assertEqual(result['state'],Download.DownloadState.DownloadCompleted)
        self.assertEqual([r['authorized'] for r in result['sent']],[False,True,False])

    def test_external_http_redirect_is_rejected(self):
        result=self.exercise(['https://urs.earthdata.nasa.gov/login',
                              'http://distribution.invalid/file.h5'])
        self.assertEqual(result['state'],Download.DownloadState.DownloadInterrupted)
        self.assertEqual(len(result['sent']),2)
        self.assertTrue(all(urlparse(r['url']).scheme=='https' for r in result['sent']))


if __name__=='__main__':
    unittest.main()
