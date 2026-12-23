# 공개 연구 자료를 이용한 실행 검증

여기서 검사하는 대상은 프로그램의 자료 판독, 조건 적용, 수치 재현과 파일 보존이다. 공개 자료를 작성한 연구자의 결론이나 현장 지반의 안전성은 평가하지 않는다. 원본은 로컬 검증 폴더에만 두며 Git과 배포 ZIP에는 포함하지 않는다.

## Bristol Dry Lake의 속도 지도

Sara Mirzaee의 [Bristol Dry Lake Sentinel-1 dataset processed with MiaplPy and Mintpy](https://zenodo.org/records/7388745), 버전 1.0.0, CC BY 4.0. 저장소 설명에 따르면 2017년 2월부터 2021년 1월까지 Sentinel-1 하행 궤도 173의 관측 157회를 처리한 자료다. 이 공개 파일은 처리된 속도 지도다. 원시 자료에서 157회 관측을 재처리했다고 해석하지 않는다.

- 아카이브는 `BristolDryLakeSenDT173.tar.xz`, 74,334,340바이트다. 게시자의 파일 지문을 대조했다. SHA-256은 `819cd55b08f80320c78ef5b61d040cda9cd1fb571415f7e13c51f62a0367919a`이다.
- 비교한 폴더는 `BristolDryLakeSenDT173/miaplpy/single_reference/geo`다. 그 안의 `geo_velocity.h5`, `geo_temporalCoherence.h5`, `geo_maskTempCoh.h5`를 사용했다. 세 파일을 압축본 안의 원본과 각각 대조했다.
- `velocity`와 `velocityStd`의 m/년 값을 배정밀도로 읽고 1,000을 곱해 mm/년으로 표시한다. 원래 격자는 237행 216열이며 EPSG 코드는 없다. 임의로 좌표계를 지정하지 않았다.
- 제품의 C# 판독 결과를 별도 h5py·NumPy 판독과 압축 파일 멤버의 스칼라 계산으로 대조했다. 결측이 먼저 적용되고 필터는 유한값에만 영향을 준다. 0은 숫자가 있는 칸의 부분집합이다.

| 항목 | 추가 필터 없음 | 시간적 일관성 ≥ 0.7 |
|---|---:|---:|
| 숫자가 있는 칸 | 40,026 | 36,678 |
| 그중 정확히 0인 칸 | 2,863 | 2,588 |
| 원본 결측 | 11,166 | 11,166 |
| 필터로 제외 | 0 | 3,348 |
| 평균 속도 (mm/년) | 1.5707454541 | 1.5512253142 |
| 최소 속도 (61행 99열, mm/년) | −28.9497096092 | −28.9497096092 |
| 최대 속도 (140행 104열, mm/년) | 21.2178621441 | 21.2178621441 |

0.7은 두 실행을 비교하기 위한 값이다. 다른 현장에 적용할 기본값으로 설정하지 않았다. 원본에서 기준점으로 표기한 180행 21열의 속도는 +0.83174696 mm/년이며 속도 표준편차는 0.14908398 mm/년이다. 프로그램은 해당 셀을 임의로 0으로 만들지 않는다.

같은 폴더의 마스크는 298행 228열이고 원점과 두 축의 간격도 다르다. 이를 선택하면 `invalid_data`와 함께 실패한다. 파일 이름이 비슷하다는 이유로 보간하지 않는다.

공개 자료를 직접 보관한 경우 실행 파일의 폴더에서 다음처럼 판독한다. 경로는 각 환경에 맞게 바꾼다.

~~~powershell
$geo = 'D:\검증\BristolDryLakeSenDT173\miaplpy\single_reference\geo'
.\GroundMotionDesk.exe inspect-velocity "$geo\geo_velocity.h5" --point 180,21
.\GroundMotionDesk.exe inspect-velocity "$geo\geo_velocity.h5" --point 180,21 --coherence "$geo\geo_temporalCoherence.h5" --threshold 0.7
~~~

## Mississippi River Delta의 시계열

Rahul Biswas, Rakesh Salunke, Sadik Khan의 [Mississippi River Delta 연구 자료](https://zenodo.org/records/20493999), CC BY 4.0에서 아래 세 파일을 사용했다. 게시된 MD5와 각 파일을 대조했다. 보정 후 변위나 연구자의 속도 제품을 재현하는 실험이 아니다. 여기서는 `timeseries.h5` 안의 변위에 직접 직선을 적합했다.

| 입력 | SHA-256 |
|---|---|
| `timeseries.h5` (1,959,788,840바이트) | `872ea226b409eadd3e541134c1b682db5e22d5e6e0a2c30f71c3ffd3faf8c8cd` |
| `maskTempCoh.h5` | `ed3c4c223737f6f162ed0cd4f830afbfcf7e0f421e242a84139ba1807b8f6d94` |
| `numInvIfgram.h5` | `0f7a710aed89125e072b5f09b7a9df075ec1f041474d51f09ff2db7ff114842f` |

세 파일을 한 폴더에 두고 다음처럼 실행한다. `numInvIfgram.h5`는 원본 옆에서 자동으로 찾는 관측 수 자료다. 이 검토에는 `inputs/ifgramStack.h5`가 없어 관측망의 연결 여부는 미확인 상태로 남는다. 0행 0열부터 세며 별도의 공간·시간 기준을 지정하지 않았다.

~~~powershell
$delta = 'D:\검증\Mississippi'
.\GroundMotionDesk.exe plan "$delta\timeseries.h5" .\삼각주 velocity --point 746,1213 --mask "$delta\maskTempCoh.h5"
.\GroundMotionDesk.exe run .\삼각주
.\GroundMotionDesk.exe review .\삼각주
.\GroundMotionDesk.exe export .\삼각주
~~~

- 2020-01-07부터 2024-12-23까지 131개 관측일, 1,471행 × 2,457열, 80 m 격자, EPSG 32616이다. 3,614,247칸 중 유효 9,208칸과 미판정 3,605,039칸을 구별한다. 공급자가 제공한 마스크를 명시적으로 골랐다.
- 단위가 m인 시선 방향 변위를 mm로 바꾸고, 경과 일수를 365.25로 나눈 시간과 상수항으로 회귀했다. 유효한 칸들의 평균은 −1.65253097 mm/년이다. 746행 1213열은 관측 131개, −0.93798313 mm/년, 직선 적합 잔차 RMSE 24.43256670 mm다. 단일 지점의 선형 추세만으로 현장 침하를 단정할 수 없다.
- 별도 h5py 판독과 NumPy 최소제곱 계산을 사용했다. GDAL로 읽은 GeoTIFF 3개에서 좌표계, 원점과 두 축 간격, 모든 칸의 관측 횟수와 결측 위치가 일치했다. 유효한 칸의 최대 절대 차이는 속도 5.69 × 10⁻¹⁴ mm/년 미만, 잔차 1.43 × 10⁻¹⁴ mm 미만이었다. 공유 ZIP의 자료 6개도 크기와 내용 지문을 대조했다.

### 같은 PC에서의 처리 시간

| 시점 | 계획 | 계산·기록 | 재검토 | 내보내기 |
|---|---:|---:|---:|---:|
| 초기 C# 실행본 | 279.94초 | 138.26초 | 2.32초 | 6.79초 |
| 청크 읽기와 배열 재사용 적용 후 | 10.42초 | 14.52초 | 1.90초 | 6.53초 |

같은 원본과 마스크를 사용해 명령을 순서대로 실행한 각 1회 관측이다. Windows x64에서 .NET 프로세서 수를 2로 지정했다. 앞뒤로 원본 지문을 확인하는 시간도 포함한다. OS 캐시와 다른 작업을 통제하지 않았고 유효한 칸이 드문 자료이므로 일반적인 성능 보장으로 사용할 수 없다.

## 실제 ASF 메타데이터 조회

[ASF 검색 API](https://docs.asf.alaska.edu/api/keywords/)와 [기선 조회](https://docs.asf.alaska.edu/vertex/baseline/)를 기준으로 공개 지역 한 곳을 조회했다. 개인 현장 좌표나 계정은 사용하지 않았다. 서비스의 보유 자료가 바뀔 수 있으므로 온라인 조회 결과는 로컬 회귀 시험 개수에 넣지 않는다.

- `catalog.search`에 `sentinel1Slc`, `POINT(-115.77 34.38)`, 2020-08-01~2021-01-25, 하행 궤도 173, 최대 20건을 지정했다. 20건을 받았고 `limited=true`였다.
- `catalog.stack`은 2021-01-01의 `S1A_IW_SLC__1SDV_20210101T134400_20210101T134427_035945_0435D5_52B3`을 기준으로 기선 자료를 조회했다. 일반 검색과 달리 기선 조회 결과에서 지역·기간을 로컬로 거른다. 응답 458건 중 30건이 남았다.
- `catalog.plan`에 VV 채널, 최대 60일, 최대 200 m, 영역 겹침 필수 조건을 전달했다. 435개 조합 중 시간 기준으로 190개를 제외해 245개 후보와 연결 성분 1개, 고립 장면 0개를 얻었다. 후보별 범위와 겹침을 재검사했다. 처리 주문과 원시 영상 다운로드는 실행하지 않았다.
