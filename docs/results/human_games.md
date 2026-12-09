# 人との対局のまとめ（自動）

対戦ページから送ってもらった棋譜（data/human_games.jsonl）の集計。`python scripts/human_games.py report` で作り直す。

受け取った対局: 109局

| AIの強さ | 局数 | 人の勝ち（同点は後手の勝ち） | うち同点 | 人から見た平均得点差 | うちヒント等あり |
|---|---:|---:|---:|---:|---:|
| strong | 49 | 23 | 1 | -2.6 | 46 |
| standard | 11 | 7 | 1 | +1.4 | 9 |
| greedy | 2 | 2 | 0 | +22.5 | 2 |
| deep | 45 | 12 | 1 | -8.9 | 35 |
| lite | 2 | 2 | 0 | +17.0 | 2 |

## 対局の一覧（押すと一手ずつ再生）

新しい50局だけ。全部は [みんなの対局](https://satou-aaaaa.github.io/carcassonne-research/research/games.html) で見られる。

- [109局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=109): 人（後手）128 − AI 98（lite、71手）
- [108局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=108): 人（先手）83 − AI 79（lite、71手）
- [107局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=107): 人（先手）87 − AI 71（deep、71手）
- [106局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=106): 人（先手）77 − AI 74（strong、71手）
- [105局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=105): 人（先手）88 − AI 107（strong、71手）
- [104局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=104): 人（先手）79 − AI 102（deep、71手）
- [103局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=103): 人（後手）91 − AI 103（deep、71手）
- [102局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=102): 人（後手）74 − AI 108（deep、71手）
- [101局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=101): 人（後手）78 − AI 81（deep、71手）
- [100局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=100): 人（先手）99 − AI 77（deep、71手）
- [99局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=99): 人（先手）90 − AI 120（standard、71手）
- [98局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=98): 人（先手）93 − AI 85（greedy、71手）
- [97局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=97): 人（後手）81 − AI 111（deep、71手）
- [96局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=96): 人（先手）71 − AI 99（strong、71手）
- [95局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=95): 人（後手）79 − AI 102（deep、71手）
- [94局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=94): 人（後手）63 − AI 88（deep、71手）
- [93局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=93): 人（後手）97 − AI 102（deep、71手）
- [92局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=92): 人（後手）79 − AI 102（deep、71手）
- [91局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=91): 人（先手）88 − AI 90（deep、71手）
- [90局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=90): 人（先手）85 − AI 102（deep、71手）
- [89局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=89): 人（先手）112 − AI 93（deep、71手）
- [88局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=88): 人（先手）82 − AI 98（deep、71手）
- [87局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=87): 人（先手）98 − AI 82（strong、71手）
- [86局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=86): 人（先手）109 − AI 110（deep、71手）
- [85局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=85): 人（後手）100 − AI 80（deep、71手）
- [84局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=84): 人（先手）100 − AI 107（deep、71手）
- [83局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=83): 人（先手）58 − AI 83（deep、71手）
- [82局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=82): 人（後手）80 − AI 99（deep、71手）
- [81局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=81): 人（先手）78 − AI 115（deep、71手）
- [80局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=80): 人（先手）91 − AI 85（deep、71手）
- [79局目](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=79): 人（先手）92 − AI 84（deep、71手）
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

## AIの読みが外れた人の手（AIの見積もりが大きく下がった順）

AI視点の評価（最新チャンピオンの線形評価、単位は得点差）が、人の手の直前と直後でどれだけ下がったか。大きいものは、AIがその手の価値を低く見ていた候補（弱点探しの出発点）。

対局の番号を押すと、対戦ページでその手の直前から一手ずつ再生できる。

| 対局 | 手数 | 置いた場所 (x, y) | 下がり幅 |
|---:|---:|---|---:|
| [33](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=33&ply=68) | 69 | (6, -2) | +26.0 |
| [35](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=35&ply=58) | 59 | (-1, 7) | +24.8 |
| [109](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=109&ply=61) | 62 | (-2, -3) | +23.2 |
| [65](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=65&ply=68) | 69 | (2, -7) | +23.1 |
| [16](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=16&ply=68) | 69 | (2, -3) | +22.5 |
| [31](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=31&ply=66) | 67 | (-1, -3) | +20.6 |
| [12](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=12&ply=52) | 53 | (4, 2) | +20.4 |
| [65](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=65&ply=66) | 67 | (-6, -3) | +20.4 |
| [42](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=42&ply=68) | 69 | (6, 1) | +20.3 |
| [52](https://satou-aaaaa.github.io/carcassonne-research/play.html#replay=52&ply=64) | 65 | (-3, 2) | +19.7 |
