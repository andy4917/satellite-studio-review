# 합성 예제로 결과 읽기

압축을 푼 폴더에서 실행합니다. 새 작업 폴더에 원본 사본과 계산 결과를 남기는 예제입니다. 간단한 설치 점검만 필요하면 `.\engine\SatSonar.Engine.exe check`를 사용하세요.

~~~powershell
.\engine\SatSonar.Engine.exe demo .\첫검토
.\engine\SatSonar.Engine.exe review .\첫검토
~~~

`첫검토\결과 안내.txt`의 0행 3열은 0, −10, −20, −30 mm 순으로 변합니다. 위성에서 멀어지는 방향입니다. 전체 8칸 중 기본 연간 속도는 4칸, 첫날과 마지막 날의 변화량은 5칸에서 계산할 수 있습니다. 빈 칸은 해당 계산에 필요한 관측이 부족한 곳입니다.

현장 대조는 `field.csv`에 있는 보간값 한 건을 제외합니다. 입사각 60°와 수평 이동 0을 가정했을 때 위성에서 환산한 하강량은 0, 20, 60 mm입니다. 첫 공통 실측일에 맞춘 현장 기록은 0, 22, 59 mm입니다. 두 자료의 차이에서 계산한 RMSE는 약 1.291 mm입니다. 예제에서만 사용하는 조건입니다.

## 같은 지점을 다른 기준일로 보기

~~~powershell
.\engine\SatSonar.Engine.exe plan .\첫검토\자료\timeseries.h5 .\다른기준일 epoch --end 2024-02-06 --reference-date 2024-01-13 --point 0,3
~~~

두 번째 관측일을 0으로 맞추면 마지막 날의 값은 −20 mm입니다. 기준일을 바꾸어도 같은 날짜들의 기울기는 유지됩니다. 이동 중인 지점을 공간 기준으로 바꾸면 기울기도 달라질 수 있습니다.

## 추가 품질 조건으로 범위 좁히기

~~~powershell
.\engine\SatSonar.Engine.exe plan .\examples\network\timeseries.h5 .\품질검토 velocity --mask .\examples\network\maskTempCoh.h5 --coherence .\examples\network\temporalCoherence.h5 --threshold 0.75
~~~

후보 칸이 줄어듭니다. 0.75는 예제 비교에만 쓰는 값입니다. 실제 지역의 기준은 자료 출처와 사용 목적에 맞춰 직접 정하세요. 검토 후 `run`을 실행해야 지도가 저장됩니다.

[명령과 산출물](../README.md) · [사용 절차와 판단 기준](../docs/WORKFLOWS.md)
