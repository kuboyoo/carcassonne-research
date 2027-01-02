# AlphaZero 型 対 今の最強（R-032、az-gate.yml）

A = AlphaZero 型（方策＋価値の網で PUCT 探索）、B = 今の最強（対戦ページの「最強」）。新しい山札で先後を入れ替える。
候補 = 勝率の95%区間の下が0.5を上回った回（採用の前に新しい山札でもう400局確かめる）。

| 日 | 世代・累計 | A | 局数 | Aの勝率 [95%区間] | 平均得点差 | 判定 | 実行 |
|---|---|---|---:|---|---:|---|---|
| 2026-12-05 | 2026-12-05 世代21・累計10,642,810局 | az:sims=800 | 408 | 0.229 [0.191, 0.272] | -13.89±0.96 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/47531113364 |
| 2026-12-06 | 2026-12-06 世代49・累計25,342,880局 | az:sims=800 | 408 | 0.263 [0.223, 0.308] | -14.89±1.00 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/47661557331 |
| 2026-12-07 | 2026-12-07 世代79・累計41,439,007局 | az:sims=800 | 408 | 0.268 [0.228, 0.313] | -13.93±0.98 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/47877289963 |
| 2026-12-08 | 2026-12-08 世代108・累計56,715,556局 | az:sims=800 | 408 | 0.262 [0.222, 0.307] | -14.26±0.95 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/48112028153 |
| 2026-12-09 | 2026-12-09 世代137・累計72,077,085局 | az:sims=800 | 408 | 0.224 [0.186, 0.267] | -15.45±0.99 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/48382498695 |
| 2026-12-10 | 2026-12-10 世代165・累計86,971,034局 | az:sims=800 | 408 | 0.256 [0.216, 0.301] | -14.11±1.05 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/48647114016 |
| 2026-12-12 | 2026-12-12 世代195・累計103,065,556局 | az:sims=800 | 408 | 0.212 [0.175, 0.254] | -14.77±0.96 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/48886327844 |
| 2026-12-12 | 2026-12-12 世代221・累計116,924,038局 | az:sims=800 | 408 | 0.255 [0.215, 0.299] | -14.43±0.98 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/49025109332 |
| 2026-12-13 | 2026-12-13 世代246・累計130,696,704局 | az:sims=800 | 408 | 0.255 [0.215, 0.299] | -14.44±1.01 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/49157427007 |
| 2026-12-15 | 2026-12-15 世代276・累計147,103,860局 | az:sims=800 | 408 | 0.221 [0.183, 0.263] | -15.39±0.94 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/49414572988 |
| 2026-12-16 | 2026-12-16 世代305・累計162,957,621局 | az:sims=800 | 408 | 0.275 [0.233, 0.320] | -13.34±1.01 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/49692351752 |
| 2026-12-16 | 2026-12-16 世代321・累計171,609,428局 | az:sims=800 | 408 | 0.229 [0.191, 0.272] | -15.41±0.96 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/49842147177 |
| 2026-12-17 | 2026-12-17 世代345・累計184,615,730局 | az:sims=800 | 408 | 0.227 [0.189, 0.270] | -14.77±0.96 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/50045668713 |
| 2026-12-18 | 2026-12-18 世代372・累計199,541,960局 | az:sims=800 | 408 | 0.254 [0.214, 0.298] | -15.03±0.99 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/50285889135 |
| 2026-12-19 | 2026-12-19 世代397・累計212,659,447局 | az:sims=800 | 408 | 0.273 [0.232, 0.318] | -13.56±1.00 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/50478594897 |
| 2026-12-20 | 2026-12-20 世代426・累計227,925,807局 | az:sims=800 | 408 | 0.263 [0.223, 0.308] | -14.56±1.05 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/50616161549 |
| 2026-12-21 | 2026-12-21 世代454・累計243,251,340局 | az:sims=800 | 408 | 0.248 [0.208, 0.292] | -15.83±0.99 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/50809414162 |
| 2026-12-22 | 2026-12-22 世代482・累計258,847,660局 | az:sims=800 | 408 | 0.213 [0.176, 0.256] | -14.71±0.94 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/51061932435 |
| 2026-12-23 | 2026-12-23 世代509・累計273,386,405局 | az:sims=800 | 408 | 0.278 [0.237, 0.324] | -13.20±0.96 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/51332597414 |
| 2026-12-24 | 2026-12-24 世代534・累計287,063,300局 | az:sims=800 | 408 | 0.217 [0.180, 0.259] | -16.09±1.03 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/51586749334 |
| 2026-12-25 | 2026-12-25 世代559・累計300,978,498局 | az:sims=800 | 408 | 0.233 [0.194, 0.276] | -15.03±0.98 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/51784748423 |
| 2026-12-26 | 2026-12-26 世代585・累計314,985,464局 | az:sims=800 | 408 | 0.222 [0.184, 0.265] | -16.87±1.00 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/51943314643 |
| 2026-12-27 | 2026-12-27 世代611・累計328,726,801局 | az:sims=800 | 408 | 0.216 [0.179, 0.258] | -15.31±0.98 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/52104704598 |
| 2026-12-28 | 2026-12-28 世代640・累計344,226,848局 | az:sims=800 | 408 | 0.241 [0.202, 0.285] | -14.86±1.02 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/52316874699 |
| 2026-12-29 | 2026-12-29 世代664・累計357,302,296局 | az:sims=800 | 408 | 0.275 [0.233, 0.320] | -12.83±0.97 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/52533698595 |
| 2026-12-30 | 2026-12-30 世代694・累計373,854,124局 | az:sims=800 | 408 | 0.227 [0.189, 0.270] | -14.51±0.94 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/52754823390 |
| 2026-12-31 | 2026-12-31 世代723・累計389,244,790局 | az:sims=800 | 408 | 0.224 [0.186, 0.267] | -15.28±0.95 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/52971634098 |
| 2027-01-01 | 2027-01-01 世代748・累計402,331,010局 | az:sims=800 | 408 | 0.237 [0.198, 0.280] | -15.52±0.99 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/53147455896 |
| 2027-01-02 | 2027-01-02 世代773・累計415,985,406局 | az:sims=800 | 408 | 0.239 [0.200, 0.283] | -14.26±0.98 | — | https://github.com/kuboyoo/carcassonne-research/actions/runs/53297259404 |
