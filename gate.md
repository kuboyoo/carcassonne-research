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
