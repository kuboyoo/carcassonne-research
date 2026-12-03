# 人との対局のまとめ（自動）

対戦ページから送ってもらった棋譜（data/human_games.jsonl）の集計。`python scripts/human_games.py report` で作り直す。

受け取った対局: 78局

| AIの強さ | 局数 | 人の勝ち（同点は後手の勝ち） | うち同点 | 人から見た平均得点差 | うちヒント等あり |
|---|---:|---:|---:|---:|---:|
| strong | 45 | 21 | 1 | -2.2 | 43 |
| standard | 10 | 7 | 1 | +4.5 | 9 |
| greedy | 1 | 1 | 0 | +37.0 | 1 |
| deep | 22 | 6 | 1 | -8.7 | 15 |

## 対局の一覧（押すと一手ずつ再生）

新しい50局だけ。全部は [みんなの対局](https://satou-aaaaa.github.io/carcassonne-research/research/games.html) で見られる。

- [78局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=78): 人（後手）115 − AI 74（deep、70手）
- [77局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=77): 人（後手）91 − AI 111（deep、71手）
- [76局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=76): 人（後手）108 − AI 108（deep、71手）
- [75局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=75): 人（先手）64 − AI 105（deep、70手）
- [74局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=74): 人（後手）84 − AI 126（deep、71手）
- [73局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=73): 人（先手）85 − AI 113（deep、71手）
- [72局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=72): 人（先手）95 − AI 90（standard、71手）
- [71局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=71): 人（後手）84 − AI 87（deep、71手）
- [70局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=70): 人（後手）81 − AI 105（deep、71手）
- [69局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=69): 人（先手）108 − AI 92（deep、71手）
- [68局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=68): 人（先手）83 − AI 106（deep、71手）
- [67局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=67): 人（先手）83 − AI 79（deep、71手）
- [66局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=66): 人（後手）114 − AI 92（deep、71手）
- [65局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=65): 人（先手）121 − AI 72（deep、71手）
- [64局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=64): 人（先手）108 − AI 122（deep、71手）
- [63局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=63): 人（先手）84 − AI 96（deep、71手）
- [62局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=62): 人（先手）48 − AI 72（deep、71手）
- [61局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=61): 人（後手）75 − AI 92（deep、71手）
- [60局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=60): 人（後手）65 − AI 101（deep、71手）
- [59局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=59): 人（後手）94 − AI 111（deep、71手）
- [58局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=58): 人（後手）82 − AI 86（deep、71手）
- [57局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=57): 人（先手）88 − AI 92（deep、71手）
- [56局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=56): 人（先手）118 − AI 81（greedy、71手）
- [55局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=55): 人（後手）106 − AI 71（strong、71手）
- [54局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=54): 人（先手）90 − AI 104（deep、71手）
- [53局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=53): 人（先手）98 − AI 88（strong、71手）
- [52局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=52): 人（先手）106 − AI 97（strong、71手）
- [51局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=51): 人（先手）82 − AI 81（strong、71手）
- [50局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=50): 人（先手）109 − AI 82（strong、71手）
- [49局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=49): 人（先手）84 − AI 97（strong、71手）
- [48局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=48): 人（先手）94 − AI 122（strong、71手）
- [47局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=47): 人（後手）98 − AI 120（strong、71手）
- [46局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=46): 人（後手）93 − AI 110（strong、71手）
- [45局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=45): 人（先手）112 − AI 98（strong、71手）
- [44局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=44): 人（後手）97 − AI 94（strong、71手）
- [43局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=43): 人（後手）104 − AI 117（strong、71手）
- [42局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=42): 人（先手）106 − AI 93（strong、71手）
- [41局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=41): 人（先手）72 − AI 95（strong、71手）
- [40局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=40): 人（先手）92 − AI 77（strong、71手）
- [39局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=39): 人（先手）108 − AI 105（strong、71手）
- [38局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=38): 人（先手）96 − AI 97（strong、71手）
- [37局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=37): 人（先手）90 − AI 110（strong、71手）
- [36局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=36): 人（先手）98 − AI 84（strong、71手）
- [35局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=35): 人（先手）115 − AI 95（strong、71手）
- [34局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=34): 人（先手）118 − AI 96（strong、71手）
- [33局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=33): 人（先手）106 − AI 137（strong、71手）
- [32局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=32): 人（先手）144 − AI 110（strong、71手）
- [31局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=31): 人（先手）117 − AI 95（strong、71手）
- [30局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=30): 人（先手）96 − AI 105（strong、71手）
- [29局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=29): 人（後手）58 − AI 78（strong、71手）

## AIの読みが外れた人の手（AIの見積もりが大きく下がった順）

AI視点の評価（最新チャンピオンの線形評価、単位は得点差）が、人の手の直前と直後でどれだけ下がったか。大きいものは、AIがその手の価値を低く見ていた候補（弱点探しの出発点）。

対局の番号を押すと、対戦ページでその手の直前から一手ずつ再生できる。

| 対局 | 手数 | 置いた場所 (x, y) | 下がり幅 |
|---:|---:|---|---:|
| [33](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=33&ply=68) | 69 | (6, -2) | +26.0 |
| [35](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=35&ply=58) | 59 | (-1, 7) | +24.8 |
| [65](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=65&ply=68) | 69 | (2, -7) | +23.1 |
| [16](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=16&ply=68) | 69 | (2, -3) | +22.5 |
| [31](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=31&ply=66) | 67 | (-1, -3) | +20.6 |
| [12](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=12&ply=52) | 53 | (4, 2) | +20.4 |
| [65](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=65&ply=66) | 67 | (-6, -3) | +20.4 |
| [42](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=42&ply=68) | 69 | (6, 1) | +20.3 |
| [52](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=52&ply=64) | 65 | (-3, 2) | +19.7 |
| [66](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=66&ply=49) | 50 | (3, 2) | +19.7 |
