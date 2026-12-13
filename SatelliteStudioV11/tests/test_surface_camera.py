"""Camera continuity must not change the native mesh or its measured scalars."""
from types import SimpleNamespace
import numpy as np
import pytest
from affine import Affine
from vtkmodules.vtkRenderingCore import vtkRenderer
from vtkmodules.util.numpy_support import vtk_to_numpy
from satellite_studio_v4.input.maps import SurfaceView


def payload():
    return dict(values=np.arange(20,dtype=float).reshape(4,5)/100,stride=1,row_offset=0,col_offset=0,
        x=288010.+np.arange(5)*20,y=4162990.-np.arange(4)*20,
        transform=Affine(20,0,288000,0,-20,4163000),crs='EPSG:32652')


class SurfaceHarness:
    """Exercise the production VTK mesh/camera path without a GPU/UI fixture."""
    show_data=SurfaceView.show_data
    scale_z=SurfaceView.scale_z
    _render_visible=SurfaceView._render_visible

    def __init__(self):
        self.renderer=vtkRenderer();self.actor=None;self.scale_bar=None;self.payload=None
        self.render_count=0;self.fit_count=0;self.height_gain=1.
        self._finalized=False;self.initialized=True
        self.vtk=SimpleNamespace(isVisible=lambda:True,
                                 GetRenderWindow=lambda:SimpleNamespace(Render=self.render))
        self.gain=SimpleNamespace(setValue=lambda x:setattr(self,'height_gain',x),value=lambda:self.height_gain)
        self.caption=SimpleNamespace(setText=lambda text:setattr(self,'title',text))

    def render(self):self.render_count+=1
    def fit(self):self.fit_count+=1;SurfaceView.fit(self)


def state(surface):
    c=surface.renderer.GetActiveCamera()
    return np.array([*c.GetPosition(),*c.GetFocalPoint(),*c.GetViewUp(),
        c.GetParallelScale(),c.GetParallelProjection(),c.GetViewAngle()])


def position_camera(surface,parallel):
    camera=surface.renderer.GetActiveCamera()
    camera.SetPosition(150,-200,250);camera.SetFocalPoint(40,-25,15);camera.SetViewUp(.2,.1,1)
    camera.SetParallelProjection(parallel);camera.SetParallelScale(37);camera.SetViewAngle(27)
    camera.SetClippingRange(1,2)


@pytest.mark.parametrize('parallel',[False,True])
def test_same_grid_date_change_preserves_camera_and_native_values(parallel):
    surface=SurfaceHarness();first=payload();dem=np.arange(20,dtype=float).reshape(4,5)+10
    surface.show_data(first,'First date','m',dem);assert surface.fit_count==1
    position_camera(surface,parallel);before=state(surface)
    for date in range(1,4):
        current={**first,'values':first['values']+date*.01};current['values'][1,2]=np.nan
        raw=current['values'].copy();current['values'].setflags(write=False)
        surface.show_data(current,f'Date {date}','m',dem)
        np.testing.assert_allclose(state(surface),before,rtol=0,atol=1e-13)
        assert surface.fit_count==1
        mesh=surface.actor.GetMapper().GetInput()
        np.testing.assert_array_equal(vtk_to_numpy(mesh.GetPointData().GetScalars()).reshape(4,5),raw)
        good=np.isfinite(raw);points=vtk_to_numpy(mesh.GetPoints().GetData()).reshape(4,5,3)
        np.testing.assert_array_equal(points[...,2][good],dem[good])
        np.testing.assert_array_equal(current['values'],raw)
        assert surface.renderer.GetActiveCamera().GetClippingRange()!=(1.,2.)
    surface.fit();assert surface.fit_count==2
    assert not np.allclose(state(surface),before)


@pytest.mark.parametrize('change', ['x','y','shape','stride','row_offset','col_offset','transform','crs'])
def test_new_grid_or_area_keeps_initial_fit(change):
    surface=SurfaceHarness();first=payload();surface.show_data(first,'First','m')
    position_camera(surface,False);before=state(surface);second={**first,'values':first['values']+.1}
    if change in ('x','y'):second[change]=first[change]+20
    elif change=='shape':second['values']=second['values'][:3];second['y']=second['y'][:3]
    elif change in ('stride','row_offset','col_offset'):second[change]+=1
    elif change=='transform':second['transform']=Affine(20,0,288020,0,-20,4163000)
    else:second['crs']='EPSG:32651'
    surface.show_data(second,'New grid','m')
    assert surface.fit_count==2
    assert not np.allclose(state(surface),before)


def test_local_grid_and_layer_georeference_date_continuity():
    for mode in ('local','layer'):
        surface=SurfaceHarness();first=payload()
        if mode=='local':first.pop('crs');first.pop('transform')
        else:
            first['layer']=SimpleNamespace(transform=first.pop('transform'),epsg=32652)
            first.pop('crs')
        surface.show_data(first,'First','1');position_camera(surface,False);before=state(surface)
        surface.show_data({**first,'values':first['values']+.3},'Next date','1')
        np.testing.assert_allclose(state(surface),before,rtol=0,atol=1e-13);assert surface.fit_count==1
