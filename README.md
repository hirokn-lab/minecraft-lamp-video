# minecraft-lamp-video

動画を Minecraft Java Edition の「光るブロックの画面」で再生するデータパックに変換するツールです。
ReplayMod の記録ファイルにカメラパスを書き込み、複数の視点を完全に同期した動画として書き出すこともできます。

- `make_lamp_display.py` … 動画 → データパック（＋音声用リソースパック）
- `make_replay_paths.py` … ReplayMod の記録にカメラパスを書き込む ／ 2本の動画を縦長ショートに合成する

動作確認: Minecraft Java Edition 26.3（データパック形式 121.0）、Windows 11、Python 3

## 仕組み

1. 動画を1コマずつグレースケールにして、画面のマス数に縮小する
2. 大津の二値化で白黒にし、3×3メディアンフィルタで1マスだけのノイズを消す
3. 前のコマと違うマスだけを取り出し、横に続くマスを1つの `fill ... strict` にまとめる
4. 1コマ1ファイルの `.mcfunction` を作り、`schedule` で次のコマを予約していく

## 必要なもの

- Python 3 と `pip install -r requirements.txt`（OpenCV、NumPy）
- ffmpeg（音声を付けるとき、ショートを合成するとき）
- 動画ファイル、または連番画像のフォルダ（このリポジトリには含めていません）

## 使い方

### 1. 変換する

```
python make_lamp_display.py 入力.mp4 --width 640 --on-block minecraft:ochre_froglight
```

`out/lampvideo` がデータパックです。ワールドの `datapacks` フォルダにコピーして、ゲーム内で `/reload` します。
`out/preview.mp4` で、白黒にした結果を先に確認できます。

主なオプション:

| オプション | 内容 |
| --- | --- |
| `--width N` | 横のマス数（縦は縦横比から自動） |
| `--fps N` | 再生fps（20の約数。既定 10） |
| `--start 秒` / `--duration 秒` | 変換する区間 |
| `--on-block` / `--off-block` | 点灯・消灯マスのブロック |
| `--plane floor\|wall` | 床に寝かせるか、壁に立てるか |
| `--origin X Y Z` | 画面の角の座標（既定 0 -60 0） |
| `--audio ファイル` | 音声を鳴らすリソースパックも作る |
| `--record N` | N倍ゆっくり再生する（録画してN倍速にする用） |

すべてのオプションは `python make_lamp_display.py -h` で確認できます。

### 2. ゲーム内で再生する

| コマンド | 内容 |
| --- | --- |
| `/function lampvideo:start` | 夜にして真上から見る位置へ移動し、再生 |
| `/function lampvideo:start_low` | 地面すれすれの視点で再生 |
| `/function lampvideo:start_rise` | 真上の近くから上昇しながら再生 |
| `/function lampvideo:stop` | 停止 |

### 3. ReplayMod で書き出す（任意）

大きい画面はリアルタイムでは描画が追いつかないため、`--record 20` でゆっくり再生して ReplayMod で記録し、20倍速で書き出します。

1. ReplayMod を入れた状態で `/function lampvideo:start` を実行し、「再生終了」が出たらタイトルへ戻る
2. Minecraft を閉じて、カメラパスを書き込む

   ```
   python make_replay_paths.py paths
   ```

   一番新しい記録に `top`（真上）・`low`（地面）・`rise`（上昇）の3つのパスが入ります。
   開始時刻は、データパックが再生開始時に出す目印（アクションバーの `LAMPSYNC_START`）から自動で見つけます。
   見つからない場合は `--t0 秒数` で指定してください。元の記録は `.bak` としてバックアップされます。

3. ReplayMod で記録を開き、`top` を 1080×810、`X` キーで `low` を読み込んで 1080×608 で書き出す
4. 2本を縦長ショートに合成する

   ```
   python make_replay_paths.py short top.mp4 low.mp4 --audio 音声.mp3 --audio-start 60
   ```

## 注意

- レッドストーンランプは点灯したまま置いても、勝手に消灯することがあります。常に光るブロック（`ochre_froglight` など）がおすすめです。
- 画面の範囲は `forceload` で常時読み込みします。不要になったら `/forceload remove all` で解除してください。
- 動画・音声の著作権は各権利者にあります。素材の利用規約を守って使ってください。

## ライセンス

MIT License
