"""Presentation labels only; installed MintPy defines every option and algorithm."""
LABELS={
 'closure_phase_bias':('Corrections','Correct closure-phase bias'),
 'iono_split_spectrum':('Corrections','Correct ionosphere using split spectrum'),
 'iono_tec':('Corrections','Estimate ionospheric delay from TEC'),
 'tropo_gacos':('Corrections','Correct atmosphere using GACOS'),
 'tropo_pyaps3':('Corrections','Correct atmosphere using weather models'),
 'tropo_phase_elevation':('Corrections','Correct height-correlated atmospheric delay'),
 'tropo_opera':('Corrections','Correct atmosphere using OPERA products'),
 'local_oscilator_drift':('Corrections','Correct local oscillator drift'),
 'solid_earth_tides':('Corrections','Correct solid Earth tides'),
 'unwrap_error_bridging':('Corrections','Correct unwrapping errors by bridging'),
 'unwrap_error_phase_closure':('Corrections','Correct unwrapping errors using phase closure'),
 'smallbaselineApp':('Analysis','Run the time-series workflow'),
 'load_data':('Input & preparation','Load interferograms into MintPy'),
 'modify_network':('Network & reference','Select interferogram connections'),
 'reference_point':('Network & reference','Choose the spatial reference pixel'),
 'reference_date':('Network & reference','Choose the zero-displacement date'),
 'ifgram_inversion':('Analysis','Estimate displacement over time'),
 'timeseries2velocity':('Analysis','Estimate ground-motion rate'),
 'dem_error':('Corrections','Correct elevation-model error'),
 'remove_ramp':('Corrections','Remove a spatial ramp'),
 'temporal_derivative':('Analysis','Calculate change between dates'),
 'temporal_average':('Analysis','Average observations over time'),
 'temporal_filter':('Analysis','Filter the time series'),
 'spatial_average':('Analysis','Average values over the map'),
 'spatial_filter':('Analysis','Filter a map'),
 'timeseries_rms':('Analysis','Measure time-series residual error'),
 'view':('Visualization','View a map'),
 'tsview':('Visualization','View pixel time series'),
 'plot_network':('Visualization','Plot the date connection network'),
 'plot_coherence_matrix':('Visualization','View pair coherence matrix'),
 'plot_transection':('Visualization','Plot a line profile'),
 'generate_mask':('Input & preparation','Create a pixel mask'),
 'mask':('Input & preparation','Apply a pixel mask'),
 'subset':('Input & preparation','Crop a dataset'),
 'geocode':('Input & preparation','Convert radar and map coordinates'),
 'info':('Inspect & utilities','Inspect file contents and metadata'),
 'diff':('Inspect & utilities','Subtract datasets'),
 'add':('Inspect & utilities','Add datasets'),
 'save_gdal':('Export','Export GeoTIFF or GDAL raster'),
 'save_kmz':('Export','Export a Google Earth map'),
 'save_kmz_timeseries':('Export','Export time series to Google Earth'),
 'save_hdfeos5':('Export','Export HDF-EOS5'),
 'save_qgis':('Export','Export for QGIS'),
}

def label(name):
    key=name.removesuffix('.py')
    if key in LABELS:return LABELS[key]
    if key.startswith('prep_'):return 'Input & preparation','Prepare '+key[5:].upper()+' metadata'
    if key.startswith('save_'):return 'Export','Export '+key[5:].replace('_',' ')
    if key.startswith(('tropo_','iono_','unwrap_error','solid_earth','local_oscil','closure_phase')):
        return 'Corrections',key.replace('_',' ').capitalize()
    if key.startswith(('plot_','multi_transect')):return 'Visualization',key.replace('_',' ').capitalize()
    return 'Inspect & utilities',key.replace('_',' ').capitalize()

CATEGORIES=['All tools','Input & preparation','Network & reference','Analysis','Corrections','Visualization','Export','Inspect & utilities']
