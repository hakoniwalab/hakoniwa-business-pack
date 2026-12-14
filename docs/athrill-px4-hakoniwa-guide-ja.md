# Athrill 上の PX4 で箱庭ドローンの x500 を飛ばし、ブラウザで見る

> 機体の物理演算は二通りから選べます。このページは **箱庭ドローン**（Hakoniwa Drone v5.2.0、MuJoCo の x500）です。PX4 の Gazebo x500（gz-sim 10）で飛ばす手順は [Gazebo 版のガイド](athrill-px4-gazebo-guide-ja.md) にあります。PX4 の ELF、Athrill、QGroundControl とブラウザでの見方はどちらも同じです。

この [Recipe](../recipes/examples/athrill-pixhawk-px4-hakoniwa-x500-viewer.yaml) で、Pixhawk 4 用の PX4（v1.17.0 の公開 `px4_fmu-v5_default.elf`、無改造）を Athrill の模擬 Pixhawk 4 で動かし、箱庭ドローンの x500 を QGroundControl（QGC）から飛ばして、ブラウザの 3D ビューで見られます。

PX4 SITL ではありません。実機用の ELF を Athrill の模擬 STM32 が実行し、箱庭ドローンの物理演算（MuJoCo）は Athrill のプロセスの中にライブラリとして入っています。PX4、模擬センサーチップ、物理演算が一つのプロセス・一つの仮想時計で進みます。

```text
athrill3 プロセス
  PX4 v1.17.0 px4_fmu-v5（無改造の ELF）
    | SPI / I2C / UART / PWM レジスタ
  Pixhawk 4 ボードモデル（ICM-20689、BMI055、MS5611、IST8310、GNSS、タイマー）
    | チップの値                       ^ モーター指令（PWM）
  箱庭センサーデバイス（in-process）
    ^ センサーのサンプル               | モーター指令
  箱庭ドローン v5.2.0 の x500（MuJoCo）
```

Athrill は箱庭アセット兼コンダクターです。センサーデバイスが機体の姿勢を箱庭 PDU に出し、WebBridge 経由でブラウザのビューアが x500 を描きます。リアルタイムペーサーが実時間に合わせるので、QGC からは実機と同じ速さで飛びます。Gazebo 版とは物理演算だけが違い、PX4 の ELF、`athrill3` のビルド（箱庭・JIT・tick skip 付き）、ペーサー、WebBridge、ビューア、QGC の接続先は同じです。

## 準備

- Apple silicon Mac（**macOS 27.2 以降**。箱庭ドローン v5.2.0 の mac 用ライブラリがこのバージョンを必要とします）、または Windows 11 の WSL2（Ubuntu 24.04、x86_64）で、Git、curl、Python 3.12 以上、CMake、C/C++ コンパイラを用意します。初回はソースとリリースファイルを取得するためネット接続が必要です。空き容量は macOS で約 __MAC_DU__、WSL2 で約 __WSL_DU__ 使います。`python3 --version` でバージョンを確認してください。 [Business Pack の入門手順](getting-started-ja.md)
- 箱庭ドローン v5.2.0 の公開バイナリ（無償版）を使います。**非商用ライセンス**です。個人利用、研究・教育、非商用の研究開発などに限られ、商用利用には別途ライセンス（Hakoniwa Drone PRO）が必要です。実行前に、利用目的がその範囲に入ることを確認してください。 [箱庭ドローンのライセンス（日本語）](https://github.com/toppers/hakoniwa-drone-core/blob/v5.2.0/LICENSE-ja.md)
- 箱庭ドローンのインストールは不要です。Recipe が GitHub のリリースから mac.zip（WSL2 では lnx.zip）を取得し、SHA-256 を確認して Workspace の中に展開します。sudo、GPU、Docker、ROS も不要です。
- 飛ばすには [QGroundControl](https://qgroundcontrol.com) を同じ PC に入れます。QGC を使わず、スクリプトで離陸とホバリングを確認することもできます（後述）。

macOS では Xcode Command Line Tools を用意し、次を実行します。

```bash
brew install cmake libyaml pkg-config
```

WSL2 の Ubuntu では、Ubuntu のターミナルで次を実行します。以降のコマンドもすべて Ubuntu のターミナルで実行します。

```bash
sudo apt-get install build-essential cmake libyaml-dev pkg-config git curl
```

Gazebo 版と違い、pixi は不要です。

## Recipe の実行

空のディレクトリで Business Pack を取得し、そのルートで操作します。部品のソースは Business Pack と同じ階層に、固定リビジョンで揃います。

```bash
git clone https://github.com/hakoniwalab/hakoniwa-business-pack.git
cd hakoniwa-business-pack
python3 tools/recipe/athrill_pixhawk.py configure px4-hakoniwa-viewer
python3 tools/recipe/athrill_pixhawk.py fetch px4-hakoniwa-viewer
python3 tools/recipe/athrill_pixhawk.py build px4-hakoniwa-viewer
python3 tools/recipe/athrill_pixhawk.py prepare px4-hakoniwa-viewer
```

__TIME_TABLE__

`python3 tools/recipe/athrill_pixhawk.py doctor px4-hakoniwa-viewer` で、Foundation と各部品が揃っているかを確認できます。

## 飛ばす

1. シミュレーションを起動します。Athrill（PX4 と箱庭ドローン）、ペーサー、WebBridge、ビューアがバックグラウンドで起動し、見る場所が表示されます。

   ```bash
   python3 tools/recipe/athrill_pixhawk.py start px4-hakoniwa-viewer
   ```

2. 見る（[見え方](#見え方)）: ブラウザで表示されたアドレスを開き、**Connect** を押します。
3. QGC の Application Settings → Comm Links で、TCP `127.0.0.1` ポート `5760` のリンクを追加して接続します。PX4 の準備ができたら離陸し、地図上の地点へ移動させます。ブラウザの 3D ビューが飛行に追従します。PX4 の MAVLink はこの TCP ポートに一つのクライアントしかつなげません。

4. 終わったら停止します。

   ```bash
   python3 tools/recipe/athrill_pixhawk.py stop px4-hakoniwa-viewer
   ```

### QGC を使わずに確認する

athrill-target-stm32 の `fly.py` が、アーム、2.5 m への離陸、40 秒のホバリングを行い、最後の 10 秒が 2.5 m ± 0.3 m に収まれば `PASS` を出します。`start` の後、QGC をつながずに Business Pack のルートで実行します。`configure` が Foundation の Python に入れた `pymavlink` を使います。

```bash
work/foundation/install/python/bin/python ../athrill-target-stm32/examples/px4-hakoniwa/fly.py
```

## 見えるもの

### 見え方

- **ブラウザの 3D ビュー**（この Recipe）: `http://127.0.0.1:8000/index.html?viewerConfigPath=/config/viewer-config-disturb-x500.json` を開き、**Connect** を押すと、地上の x500 が表示されます。描画は hakoniwa-threejs-drone です。
- **Hawkeye**（別の Recipe）: PX4 の MAVLink を UDP で受けて、PX4 Hawkeye で機体を見る方法もあります。同じ PX4 と箱庭ドローンの x500 を使う [Hawkeye 版のガイド](athrill-px4-hawkeye-guide-ja.md) を参照してください。この Recipe とはまだ組み合わせていません。

### ログ

- PX4 のコンソールは `work/recipes/athrill-pixhawk-px4-hakoniwa-x500-viewer/logs/athrill.out` に出ます。`tail -f` で追えます。
- 速度は `logs/pacer.out` に 2 秒ごとに出ます。`rtf` はシミュレーション時間と実時間の比で、`1.000` が実時間です。`idle` が 100% 近ければ、シミュレーションはもっと速く走れるのをペーサーが実時間に抑えています。`idle` が 0% 近くで `rtf` が 1 を下回るなら、その PC ではシミュレーションが実時間に追いつけていません。
- `logs/web_bridge.err` の `[monitor][error] runtime init failed: mux open error=8` は、この Recipe で使わない WebBridge のモニター機能のもので、3D ビューには影響しません。
- 次のログは模擬ボードの構成によるもので、飛行には影響しません。
  - PX4: `ERROR [bsondump] open '/fs/mtd_caldata' failed`（校正データ領域が無い）、px4io の `Failed to communicate with IO, abort` などの一連のエラー（IO コプロセッサを模擬していない）。`fly.py` の出力にも `PX4: Failed to communicate with IO, abort.` が出ます。
  - 起動直後の `Arming denied: Resolve system health failures first` や `MAG #0 failed: STALE!`。推定器が安定するまでの数秒間に出ます。`fly.py` はその後アームします。QGC から飛ばすときは、数秒待ってからアームし直します。
- PX4 の飛行ログ（ULog）は仮想 SD カードの `/fs/microsd/log/` の下に、仮想時計の日付のディレクトリで作られます。

## 確認結果

__RESULTS__

## 制限

- macOS では箱庭ドローン v5.2.0 の mac 用ライブラリが macOS 27.2 以降を必要とします。それより前の macOS では動きません。
- Windows ネイティブは対象外です（WSL2 の Ubuntu を使います）。
- 模擬ボードは Pixhawk 4 です。モーターは FMU 出力の PWM で駆動します。DShot の ESC やモーター停止の模擬は、athrill-target-stm32 の [docs/dshot.md](https://github.com/hakoniwalab/athrill-target-stm32/blob/main/docs/dshot.md) と Athrill Studio の Recipe（`athrill-studio-px4-motor-fault`）にあります。
- この手順で観察するのはソフトウェア上の飛行です。実機の性能を保証するものではありません。
- 箱庭ドローンの機体はプロセスの中にあるので、MuJoCo のビューアや、別のプロセスの箱庭アセットとしての機体は使いません。2 アセット構成（箱庭ドローンの機体サービスを別プロセスで動かす）は Recipe `athrill-pixhawk-px4-hakoniwa-x500` です。

## 構成とライセンス

Recipe は Athrill STM32 を箱庭・JIT・tick skip 付きでビルドし、athrill-device の in-process センサーデバイス（`libhako_sensor_device_inproc_motor`。機体の姿勢を箱庭 PDU に出す版）を Foundation の箱庭コアと箱庭ドローン v5.2.0 に対してビルドします。実行は athrill-target-stm32 の `examples/px4-hakoniwa/run.sh` で、機体の設定は箱庭ドローンの `config/drone/x500-athrill-px4` です。部品の固定リビジョンは [Recipe YAML](../recipes/examples/athrill-pixhawk-px4-hakoniwa-x500-viewer.yaml) にあります。箱庭を使わない実行手順は athrill-target-stm32 の [docs/hakoniwa.md](https://github.com/hakoniwalab/athrill-target-stm32/blob/main/docs/hakoniwa.md#in-process) と [クイックスタート](https://github.com/hakoniwalab/athrill-target-stm32/blob/main/docs/px4-hakoniwa-quickstart.md) にあります。

- 箱庭ドローン v5.2.0（hakoniwa-drone-core の公開バイナリ）は非商用ライセンスです。 [ライセンス（日本語）](https://github.com/toppers/hakoniwa-drone-core/blob/v5.2.0/LICENSE-ja.md)
- PX4 は BSD 3-Clause です。 [PX4 のライセンス](https://github.com/PX4/PX4-Autopilot/blob/v1.17.0/LICENSE)
- MuJoCo は Apache 2.0 です。
- Athrill STM32 のターゲットは MIT、Athrill コアは TOPPERS ライセンスです。 [Athrill STM32 のライセンス](https://github.com/hakoniwalab/athrill-target-stm32/blob/main/LICENSE) · [TOPPERS ライセンス](https://www.toppers.jp/license.html)
