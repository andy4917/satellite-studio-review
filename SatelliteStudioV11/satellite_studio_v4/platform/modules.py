"""Released and unavailable module states."""
from dataclasses import dataclass
@dataclass(frozen=True)
class Module:
    id:str
    name:str
    state:str
    description:str
MODULES=(
    Module('insar','InSAR','AVAILABLE','Satellite data, MintPy processing, result maps, time series and terrain viewing.'),
    Module('moran','Moran 공간분석','AVAILABLE','Global / Local Moran, correlogram, bivariate Moran, Moran eigenvectors, temporal Moran / LISA and related inference checks.'),
    Module('nisar','NISAR','곧 출시','Coming soon. Project creation and workspace entry are unavailable.'),
)
