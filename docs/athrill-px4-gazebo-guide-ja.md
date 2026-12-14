# Athrill 上の PX4 で Gazebo の x500 を飛ばし、ブラウザで見る

この [Recipe](../recipes/examples/athrill-pixhawk-px4-gazebo-x500-viewer.yaml) で、Pixhawk 4 用の PX4（v1.17.0 の公開 `px4_fmu-v5_default.elf`、無改造）を Athrill の模擬 Pixhawk 4 で動かし、PX4 の Gazebo x500 を QGroundControl（QGC）から飛ばして、ブラウザの 3D ビューで見られます。

PX4 SITL ではありません。SITL では PC 向けにビルドした PX4 が、別プロセスの `gz sim` と gz-transport で通信します。この Recipe では、実機用の ELF を Athrill の模擬 STM32 が実行し、Gazebo（gz-sim 10）は Athrill のプロセスの中にライブラリとして入っています。PX4、模擬センサーチップ、物理演算が一つのプロセス・一つのスレッド・一つの仮想時計で進み、センサーのサンプル 1 回が Gazebo の物理ステップ 1 回（500 µs）です。

```text
athrill3 プロセス（1 スレッド）
  PX4 v1.17.0 px4_fmu-v5（無改造の ELF）
    | SPI / I2C / UART / PWM レジスタ
  Pixhawk 4 ボードモデル（BMI055、MS5611、IST8310、GNSS、タイマー）
    | チップの値                       ^ モーター指令
  センサーホスト（チップごとの取り付け、ノイズ）
    ^ 1 ステップ後の真の運動            | ローター回転数
  Gazebo リンク: gz::sim::Server を 500 µs ごとに RunOnce
```

Athrill は箱庭アセット兼コンダクターです。センサーデバイスが機体の姿勢を箱庭 PDU に出し、WebBridge 経由でブラウザのビューアが x500 を描きます。リアルタイムペーサーが実時間に合わせるので、QGC からは実機と同じ速さで飛びます。

## 準備

- Apple silicon Mac（macOS 14 以降）で、Git、curl、Python 3.12 以上、CMake、C/C++ コンパイラ（Xcode Command Line Tools）を用意します。初回はソースとリリースファイルを取得するためネット接続が必要です。空き容量は約 3.2 GB 使います。 [Business Pack の入門手順](getting-started-ja.md)
- Gazebo のインストールは不要です。gz-sim 10 とその依存ライブラリは [pixi](https://pixi.sh) が Workspace の中に入れます（約 2 GB）。sudo、GPU、Docker、ROS も不要です。
- 飛ばすには [QGroundControl](https://qgroundcontrol.com) を同じ PC に入れます。QGC を使わず、スクリプトで離陸とホバリングを確認することもできます（後述）。

macOS では次を実行します。

```bash
brew install cmake libyaml pkg-config
```

pixi がまだ無ければ入れます。`~/.pixi/bin` に入るので、使うターミナルの `PATH` に追加します。Recipe のツールは `pixi` コマンドを `PATH` から探します。

```bash
curl -fsSL https://pixi.sh/install.sh | sh
export PATH="$HOME/.pixi/bin:$PATH"
pixi --version
```

インストーラーはシェルの起動ファイルにも `~/.pixi/bin` を追加するので、新しく開いたターミナルではこの `export` は不要です。

## Recipe の実行

空のディレクトリで Business Pack を取得し、そのルートで操作します。部品のソースは Business Pack と同じ階層に、固定リビジョンで揃います。

```bash
git clone https://github.com/hakoniwalab/hakoniwa-business-pack.git
cd hakoniwa-business-pack
python3 tools/recipe/athrill_pixhawk.py configure px4-gazebo
python3 tools/recipe/athrill_pixhawk.py fetch px4-gazebo
python3 tools/recipe/athrill_pixhawk.py build px4-gazebo
python3 tools/recipe/athrill_pixhawk.py prepare px4-gazebo
```

| コマンド | 内容 | 所要時間の目安（Apple M2 Pro、空の状態から） |
| --- | --- | --- |
| `configure` | Business Pack Foundation（箱庭コア）をビルドし、部品のソースを取得します | 約 6 分（ほとんどが初回の Foundation ビルド） |
| `fetch` | athrill-target-stm32 v0.5.0 の PX4 ELF を取得し、SHA-256 を確認します | 数秒 |
| `build` | pixi で gz-sim 10 の環境を作り、`athrill3`（箱庭・JIT・tick skip 付き）と Gazebo 用センサーデバイスをビルドします | 約 30 秒 |
| `prepare` | PX4 を一度起動して x500 のパラメーターを模擬 F-RAM に保存します | 約 1 分 |

`python3 tools/recipe/athrill_pixhawk.py doctor px4-gazebo` で、Foundation と各部品が揃っているかを確認できます。

## 飛ばす

1. シミュレーションを起動します。Athrill（PX4 と Gazebo）、ペーサー、WebBridge、ビューアがバックグラウンドで起動し、見る場所が表示されます。

   ```bash
   python3 tools/recipe/athrill_pixhawk.py start px4-gazebo
   ```

2. ブラウザで表示されたアドレス（`http://127.0.0.1:8000/index.html?viewerConfigPath=/config/viewer-config-disturb-x500.json`）を開き、**Connect** を押します。地上の x500 が表示されます。

3. QGC の Application Settings → Comm Links で、TCP `127.0.0.1` ポート `5760` のリンクを追加して接続します。PX4 の準備ができたら離陸し、地図上の地点へ移動させます。ブラウザの 3D ビューが飛行に追従します。PX4 の MAVLink はこの TCP ポートに一つのクライアントしかつなげません。

4. 終わったら停止します。

   ```bash
   python3 tools/recipe/athrill_pixhawk.py stop px4-gazebo
   ```

### QGC を使わずに確認する

athrill-target-stm32 の `fly.py` が、アーム、2.5 m への離陸、40 秒のホバリングを行い、最後の 10 秒が 2.5 m ± 0.3 m に収まれば `PASS` を出します。`start` の後、QGC をつながずに Business Pack の一つ上の階層で実行します（`pymavlink` 入りの pixi 環境の Python を使います）。

```bash
cd ../athrill-device-gazebo/board/gazebo
pixi run python3 ../../../athrill-target-stm32/examples/px4-hakoniwa/fly.py
```

## 見えるもの

- PX4 のコンソールと機体の状態は `work/recipes/athrill-pixhawk-px4-gazebo-x500-viewer/logs/athrill.out` に出ます。`GZ` で始まる行が、シミュレーション時間 0.1 秒ごとの時刻、位置（x 北、y 西、z 上、m）、速度、姿勢、ローター回転数です。`tail -f` で追えます。
- 速度は `logs/pacer.out` に 2 秒ごとに出ます。`rtf` はシミュレーション時間と実時間の比で、`1.000` が実時間です。`idle` が 100% 近ければ、シミュレーションはもっと速く走れるのをペーサーが実時間に抑えています。
- Gazebo 自身のワールドログが `gz-log/` に残り、Gazebo で再生できます。
- `logs/web_bridge.err` の `[monitor][error] runtime init failed: mux open error=8` は、この Recipe で使わない WebBridge のモニター機能のもので、3D ビューには影響しません。
- PX4 のログに出る `ERROR [bsondump] open '/fs/mtd_caldata' failed` は、模擬ボードに校正データ領域が無いためで、飛行には影響しません。

## 確認結果

2026-12-15、Apple M2 Pro（macOS arm64）で、空のディレクトリからこのページの手順どおりに実行しました。Business Pack は `925c887` です。

- `configure` 364 秒、`fetch` 6 秒、`build` 27 秒、`prepare` 73 秒、ディスク 3.2 GB。
- `start` 後、ビューアのアドレスが HTTP 200 を返し、ペーサーは `rtf=1.001 idle=100%`。
- `fly.py` で `PASS`（最後の 10 秒 2.48〜2.50 m、RTF 1.04）。`stop` で全プロセスが終了。

QGC からの飛行とブラウザの 3D 表示は、2026-11-29 の検証（Recipe YAML の `validation`）で確認済みです。今回は確認していません。

## 制限

- Linux（WSL2 の Ubuntu 24.04、x86_64）は検証途中です。2026-11-30 の検証では、その PC ではペーサーなしでも実時間を下回りました（RTF 0.61〜0.65）。Windows ネイティブは対象外です。
- 模擬ボードは軽量版の Pixhawk 4 です。ICM-20689 は外しているので、IMU は BMI055 だけです。
- この手順で観察するのはソフトウェア上の飛行です。実機の性能を保証するものではありません。
- QGC 以外に二つ目の MAVLink クライアントを同時につなぐ設定（`MAVLINK_TCP_PORT2`）は、まだ動きません。

## 構成とライセンス

Recipe は Athrill STM32 を箱庭・JIT・tick skip 付きでビルドし、athrill-device の Gazebo 用センサーデバイスを pixi の gz-sim 10 環境でビルドします。部品の固定リビジョンは [Recipe YAML](../recipes/examples/athrill-pixhawk-px4-gazebo-x500-viewer.yaml) にあります。箱庭を使わないヘッドレスの実行手順は athrill-device の [board/gazebo/README.md](https://github.com/hakoniwalab/athrill-device/blob/main/board/gazebo/README.md) にあります。

- PX4 と PX4-gazebo-models は BSD 3-Clause です。 [PX4 のライセンス](https://github.com/PX4/PX4-Autopilot/blob/v1.17.0/LICENSE)
- Gazebo（gz-sim）は Apache 2.0 です。
- Athrill STM32 のターゲットは MIT、Athrill コアは TOPPERS ライセンスです。 [Athrill STM32 のライセンス](https://github.com/hakoniwalab/athrill-target-stm32/blob/main/LICENSE) · [TOPPERS ライセンス](https://www.toppers.jp/license.html)
