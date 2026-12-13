"""Compact physical axis labels for narrow slope sections."""
import numpy as np
from vtkmodules.vtkCommonCore import vtkStringArray


def configure_slope_axes(axes,bounds):
    axes.SetBounds(bounds)
    axes.SetXTitle('X (m)');axes.SetYTitle('Y (m)');axes.SetZTitle('Z (m)')
    axes.SetUse2DMode(False);axes.SetUseTextActor3D(True)
    axes.SetTitleOffset((30.,30.));axes.SetLabelOffset(10.);axes.SetScreenSize(9)
    # The visible outer edges swap when the camera passes an axis. Omit
    # corner labels on *all* axes rather than assuming one fixed shared
    # corner. Interior values remain at their exact metric positions.
    positions=((5,{1,3}),(3,{1}),(3,{1}))
    for axis in range(3):
        count,visible=positions[axis]
        labels=vtkStringArray()
        for index,value in enumerate(np.linspace(bounds[axis*2],bounds[axis*2+1],count)):
            labels.InsertNextValue(f'{value:.3g}' if index in visible else '')
        axes.SetAxisLabels(axis,labels)
        axes.GetTitleTextProperty(axis).ItalicOff();axes.GetTitleTextProperty(axis).BoldOff()
        axes.GetLabelTextProperty(axis).ItalicOff();axes.GetLabelTextProperty(axis).BoldOff()
    axes.XAxisMinorTickVisibilityOff();axes.YAxisMinorTickVisibilityOff();axes.ZAxisMinorTickVisibilityOff()
