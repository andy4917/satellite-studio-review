"""Catalog recovery tests with temporary files and no network or browser instance."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import hashlib
import tempfile
import unittest
import zipfile

from satellite_studio_v4.platform.catalog_downloads import CatalogDownloads
from satellite_studio_v4.platform.research_files import verify_file


class Text:
    def __init__(self, value=''):self.value=value
    def text(self):return self.value
    def setText(self, value):self.value=value
    def setEnabled(self, value):self.enabled=value


class Queue(CatalogDownloads):
    """Only the state read by CatalogDownloads; never opens QWebEngine or saves a project."""
    def __init__(self, folder, records):
        self.folder=Text(str(folder));self.records=records;self.project=object()
        self.tabs=SimpleNamespace(currentIndex=lambda:0,setCurrentIndex=lambda _:None,setCurrentWidget=lambda _:None)
        self.downloads_page=object()
        self.native=SimpleNamespace(status=Text());self.native_page=object()
        self.hyp3=SimpleNamespace(request_render=lambda:None,status=Text())
        self.closed=False;self.verifying=set();self.requests={};self.refresh_button=Text()
        self.notice='';self.added=[];self.pumped=0
    def connect_vertex(self):pass
    def save(self, **_):pass
    def refresh_rows(self):pass
    def add_row(self, record):self.added.append(record)
    def pump_catalog(self):self.pumped+=1


def immediate(work, done, failed):
    try:result=work()
    except Exception as exc:failed(str(exc))
    else:done(result)


class CatalogDownloadRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.folder=Path(self.temp.name)
        self.background=patch('satellite_studio_v4.platform.catalog_downloads.background',immediate)
        self.background.start()
        self.task=dict(catalog_url='https://datapool.asf.alaska.edu/SLC/SA/example.zip',
                       name='example.zip',product_id='example',file_kind='zip')

    def tearDown(self):
        self.background.stop();self.temp.cleanup()

    def archive(self, name='example.zip', payload=b'EXAMPLE-SCIENCE-DATA'):
        path=self.folder/name
        with zipfile.ZipFile(path,'w',compression=zipfile.ZIP_STORED) as archive:
            archive.writestr('sample.txt',payload)
        return path

    def record(self, path, **extra):
        result=dict(self.task,id='saved-product',native=True,status='Complete',
                    path=str(path),received=path.stat().st_size,total=path.stat().st_size,
                    destination=str(self.folder),**verify_file(path))
        result.update(extra);return result

    def test_deleted_complete_product_is_queued_again_using_same_record(self):
        path=self.archive();record=self.record(path);path.unlink()
        owner=Queue(self.folder,[record]);owner.requests[record['id']]=object()
        self.assertTrue(owner.queue_catalog([self.task]))
        self.assertEqual(len(owner.records),1)
        self.assertEqual(record['status'],'Queued')
        self.assertEqual(record['previous_attempts'],[str(path)])
        self.assertNotIn(record['id'],owner.requests)
        self.assertEqual(record['total'],-1)
        self.assertIn('1 files queued',owner.native.status.text())

    def test_changed_size_is_requeued_without_removing_existing_bytes(self):
        path=self.archive();record=self.record(path,status='Extracted',extracted='old-folder')
        path.write_bytes(b'partial product')
        owner=Queue(self.folder,[record]);self.assertTrue(owner.queue_catalog([self.task]))
        self.assertEqual(record['status'],'Queued');self.assertNotIn('extracted',record)
        self.assertEqual(path.read_bytes(),b'partial product')

    def test_explicit_reselection_restores_valid_hidden_record_without_duplicate(self):
        path=self.archive();record=self.record(path,erased=True)
        owner=Queue(self.folder,[record]);self.assertTrue(owner.queue_catalog([self.task]))
        self.assertEqual(record['status'],'Complete');self.assertNotIn('erased',record)
        self.assertEqual(len(owner.records),1);self.assertEqual(owner.added,[])
        self.assertIn('0 files queued',owner.native.status.text())

    def test_duplicate_selection_never_adds_second_active_transfer(self):
        path=self.archive();record=self.record(path,status='Downloading',erased=True)
        owner=Queue(self.folder,[record]);self.assertTrue(owner.queue_catalog([self.task,self.task]))
        self.assertEqual(len(owner.records),1);self.assertEqual(record['status'],'Downloading')
        self.assertNotIn('erased',record)

    def test_same_size_crc_damage_is_not_reported_complete_by_deep_refresh(self):
        path=self.archive();record=self.record(path)
        data=bytearray(path.read_bytes());data[data.index(b'EXAMPLE-SCIENCE-DATA')]^=1;path.write_bytes(data)
        owner=Queue(self.folder,[record]);owner.refresh_downloads(deep=True)
        self.assertEqual(record['status'],'Failed');self.assertIn('ZIP integrity',record['error'])
        self.assertIn('0 valid, 1 missing or invalid',owner.notice)
        self.assertFalse(owner.verifying);self.assertTrue(owner.refresh_button.enabled)

    def test_same_size_valid_xml_change_is_caught_by_stored_sha256(self):
        path=self.folder/'burst.xml';path.write_bytes(b'<burst>1</burst>')
        record=self.record(path,file_kind='xml');path.write_bytes(b'<burst>2</burst>')
        owner=Queue(self.folder,[record]);owner.refresh_downloads(deep=True)
        self.assertEqual(record['status'],'Failed');self.assertIn('checksum changed',record['error'])

    def test_provider_md5_is_checked_even_without_previous_sha256(self):
        path=self.folder/'burst.xml';path.write_bytes(b'<burst>1</burst>')
        record=self.record(path,file_kind='xml',md5=hashlib.md5(path.read_bytes()).hexdigest())
        record.pop('sha256');path.write_bytes(b'<burst>2</burst>')
        owner=Queue(self.folder,[record]);owner.refresh_downloads(deep=True)
        self.assertEqual(record['status'],'Failed');self.assertIn('ASF checksum mismatch',record['error'])

    def test_unchanged_asf_and_hyp3_keep_completed_statuses_after_deep_refresh(self):
        records=[self.record(self.archive('asf.zip'),error='old error'),
                 self.record(self.archive('hyp3.zip'),id='hyp3',source='hyp3',status='Extracted')]
        owner=Queue(self.folder,records);owner.refresh_downloads(deep=True)
        self.assertEqual([r['status'] for r in records],['Complete','Extracted'])
        self.assertTrue(all(not r['error'] for r in records));self.assertIn('2 valid, 0 missing',owner.notice)

    def test_missing_file_is_reported_missing_on_refresh(self):
        path=self.archive();record=self.record(path);path.unlink()
        owner=Queue(self.folder,[record]);owner.refresh_downloads(deep=True)
        self.assertEqual(record['status'],'Missing')

    def test_startup_shallow_refresh_only_checks_presence_and_size(self):
        path=self.archive();record=self.record(path)
        owner=Queue(self.folder,[record])
        with patch('satellite_studio_v4.platform.catalog_downloads.verify_file') as verifier:
            owner.refresh_downloads(deep=False);verifier.assert_not_called()
        self.assertEqual(record['status'],'Complete')
        path.write_bytes(b'partial')
        owner.refresh_downloads(deep=False);self.assertEqual(record['status'],'Failed')

    def test_finished_refresh_does_not_overwrite_new_transfer_state(self):
        path=self.archive();record=self.record(path);owner=Queue(self.folder,[record])
        callbacks=[]
        with patch('satellite_studio_v4.platform.catalog_downloads.background',lambda *args:callbacks.append(args)):
            owner.refresh_downloads(deep=True)
        work,done,_=callbacks[0];updates=work()
        record.update(status='Queued',path=str(self.folder/'new-download.zip'))
        done(updates)
        self.assertEqual(record['status'],'Queued');self.assertTrue(record['path'].endswith('new-download.zip'))
        self.assertFalse(owner.verifying)


if __name__=='__main__':unittest.main()
