# Athrill 上の PX4 で Gazebo の x500 を飛ばし、ブラウザで見る

> 機体の物理演算は二通りから選べます。このページは **Gazebo**（gz-sim 10、PX4 の x500）です。箱庭ドローン（Hakoniwa Drone v5.2.0、MuJoCo の x500）で飛ばす手順は [箱庭ドローン版のガイド](athrill-px4-hakoniwa-guide-ja.md) にあります。PX4 の ELF、Athrill、QGroundControl とブラウザでの見方はどちらも同じです。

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

画面なしで速さを比べた結果は [物理演算が Gazebo のときと箱庭ドローンのときの速さ](athrill-px4-physics-speed-ja.md) にあります。

## 準備

- Apple silicon Mac（macOS 14 以降）、または Windows 11 の WSL2（Ubuntu 24.04、x86_64）で、Git、curl、Python 3.12 以上、CMake、C/C++ コンパイラを用意します。初回はソースとリリースファイルを取得するためネット接続が必要です。空き容量は macOS で約 3.2 GB、WSL2 で約 3.8 GB 使います。`python3 --version` でバージョンを確認してください。 [Business Pack の入門手順](getting-started-ja.md)
- Gazebo のインストールは不要です。gz-sim 10 とその依存ライブラリは [pixi](https://pixi.sh) が Workspace の中に入れます（約 2 GB）。sudo、GPU、Docker、ROS も不要です。
- ブラウザと並べて Hawkeye でも見る場合は、PX4 Hawkeye v0.5.0 以降を入れます（任意。[Hawkeye で見る](#hawkeye-で見るブラウザと並べて)）。
- 飛ばすには [QGroundControl](https://qgroundcontrol.com) を同じ PC に入れます。QGC を使わず、スクリプトで離陸とホバリングを確認することもできます（後述）。

macOS では Xcode Command Line Tools を用意し、次を実行します。

```bash
brew install cmake libyaml pkg-config
```

WSL2 の Ubuntu では、Ubuntu のターミナルで次を実行します。以降のコマンドもすべて Ubuntu のターミナルで実行します。

```bash
sudo apt-get install build-essential cmake libyaml-dev pkg-config git curl
```

pixi がまだ無ければ入れます。`~/.pixi/bin` に入るので、使うターミナルの `PATH` に追加します。Recipe のツールは `pixi` コマンドを `PATH` から探します。

```bash
curl -fsSL https://pixi.sh/install.sh | sh
export PATH="$HOME/.pixi/bin:$PATH"
pixi --version
```

インストーラーはシェルの起動ファイル（`~/.zshrc` や `~/.bashrc`）にも `~/.pixi/bin` を追加するので、新しく開いた対話ターミナルではこの `export` は不要です。スクリプトや `bash -lc` のような非対話シェルから実行するときは、その中で `export` してください。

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

| コマンド | 内容 | macOS（Apple M2 Pro） | WSL2（Ubuntu 24.04） |
| --- | --- | --- | --- |
| `configure` | Business Pack Foundation（箱庭コア）をビルドし、部品のソースを取得します | 約 6 分 | 約 8 分 |
| `fetch` | athrill-target-stm32 v0.5.0 の PX4 ELF を取得し、SHA-256 を確認します | 数秒 | 数秒 |
| `build` | pixi で gz-sim 10 の環境を作り、`athrill3`（箱庭・JIT・tick skip 付き）と Gazebo 用センサーデバイスをビルドします | 約 30 秒 | 約 1.5 分 |
| `prepare` | PX4 を一度起動して x500 のパラメーターを模擬 F-RAM に保存します | 約 1 分 | 約 30 秒 |

時間は空の状態からの一例です。`configure` のほとんどは初回の Foundation ビルドで、PC によって変わります。

`python3 tools/recipe/athrill_pixhawk.py doctor px4-gazebo` で、Foundation と各部品が揃っているかを確認できます。

## 飛ばす

1. シミュレーションを起動します。Athrill（PX4 と Gazebo）、ペーサー、WebBridge、ビューアがバックグラウンドで起動し、見る場所が表示されます。

   ```bash
   python3 tools/recipe/athrill_pixhawk.py start px4-gazebo
   ```

2. ブラウザで表示されたアドレス（`http://127.0.0.1:8000/index.html?viewerConfigPath=/config/viewer-config-disturb-x500.json`）を開き、**Connect** を押します。地上の x500 が表示されます。

3. QGC の Application Settings → Comm Links で、TCP `127.0.0.1` ポート `5760` のリンクを追加して接続します。PX4 の準備ができたら離陸し、地図上の地点へ移動させます。ブラウザの 3D ビューが飛行に追従します。この TCP ポートには一つのクライアントしかつなげません。Hawkeye と QGC を同時に使うときは `--udp` で起動します（[Hawkeye で見る](#hawkeye-で見るブラウザと並べて)）。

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

`--udp` で起動したときは、QGC を閉じて、QGC 用の UDP ポートを引数に渡します。Hawkeye は開いたままで構いません。

```bash
pixi run python3 ../../../athrill-target-stm32/examples/px4-hakoniwa/fly.py udpin:127.0.0.1:14550
```

## 見えるもの

### ブラウザの 3D ビュー

`start` が表示するアドレスを開き、**Connect** を押します。物理演算の中の x500 が描かれます。

### Hawkeye で見る（ブラウザと並べて）

PX4 が送る MAVLink を [Hawkeye](https://github.com/PX4/Hawkeye) で受けて、ファームウェアが推定している機体を見られます。ブラウザの 3D ビューはそのまま使えるので、二つを並べます。

1. Hawkeye v0.5.0 以降を入れます。macOS では次を実行します。ほかの OS は [Hawkeye のインストール手順](https://px4.github.io/Hawkeye/installation) を見てください。

   ```bash
   brew install PX4/px4/hawkeye
   ```

2. 起動中なら `stop` してから、`--udp` を付けて起動します。PX4 の MAVLink（TELEM1）は、TCP 5760 で待ち受ける代わりに、UDP で `127.0.0.1:19410`（Hawkeye）と `127.0.0.1:14550`（QGC）へ送られます。

   ```bash
   python3 tools/recipe/athrill_pixhawk.py start px4-gazebo --udp
   ```

3. Hawkeye を起動します。UDP 19410 で待ち受け、PX4 が動いていれば自動でつながります。先に Hawkeye を起動しておいても構いません。

   ```bash
   hawkeye
   ```

   デスクトップ版で開始画面が出たときは **Connect to a vehicle** を選びます。

4. 飛ばします。QGC は UDP 14550 に自動でつながり、リンクの追加は不要です。Hawkeye と QGC は同時に使えます。

いまどちらの接続かは、`start` の表示と `status` の `MAVLink:` の行で分かります。`--udp` を付けずに起動すると TCP 5760 に戻ります。送り先を変えるときは `--udp 192.168.0.10@19410 --udp 127.0.0.1@14550` のように IPv4 アドレスとポートで指定します（既定の送り先と置き換わります）。

**二つのビューが見せるもの**: Hawkeye と QGC に出るのは、ファームウェアが模擬センサーから**推定した**機体の状態です。ブラウザに出るのは、物理演算の中の**真の**機体で、MAVLink を通らず箱庭 PDU で届きます。正常な飛行ではほぼ重なります。ファームウェアの停止、モーターの故障、GPS のなりすましなどで推定と真値がずれると、その差が画面の差として見えます。

### WSL2 から Windows 側の Hawkeye / QGC に送る

WSL2 の既定のネットワーク（NAT）では、WSL2 の `127.0.0.1` に送った UDP は Windows に届きません。`wslinfo --networking-mode` が `nat` なら、Ubuntu のターミナルで Windows 側のアドレスを調べて送り先に指定します。WSL の設定変更は不要です。

```bash
W=$(ip route show default | awk '{print $3}')
python3 tools/recipe/athrill_pixhawk.py start px4-gazebo --udp "$W@19410" --udp "$W@14550"
```

アドレスは Windows の再起動などで変わるので、毎回調べます。届かないときは、Windows ファイアウォールで受信側のアプリ（Hawkeye、QGC）への受信が許可されているかを確かめてください。ミラーモード（`mirrored`）では `--udp` だけで届くはずですが、確認していません。

ブラウザのビューア（`127.0.0.1:8000`）と、`--udp` なしのときの TCP `127.0.0.1:5760` は、NAT のままでも Windows 側から届きます。

### ログ

- PX4 のコンソールと機体の状態は `work/recipes/athrill-pixhawk-px4-gazebo-x500-viewer/logs/athrill.out` に出ます。`GZ` で始まる行が、シミュレーション時間 0.1 秒ごとの時刻、位置（x 北、y 西、z 上、m）、速度、姿勢、ローター回転数です。`tail -f` で追えます。
- 速度は `logs/pacer.out` に 2 秒ごとに出ます。`rtf` はシミュレーション時間と実時間の比で、`1.000` が実時間です。`idle` が 100% 近ければ、シミュレーションはもっと速く走れるのをペーサーが実時間に抑えています。`idle` が 0% 近くで `rtf` が 1 を下回るなら、その PC ではシミュレーションが実時間に追いつけていません（後述の WSL2 の結果を参照）。
- Gazebo 自身のワールドログが `gz-log/` に残り、Gazebo で再生できます。
- `logs/web_bridge.err` の `[monitor][error] runtime init failed: mux open error=8` は、この Recipe で使わない WebBridge のモニター機能のもので、3D ビューには影響しません。
- 次のログは模擬ボードの構成によるもので、飛行には影響しません。
  - PX4: `ERROR [bsondump] open '/fs/mtd_caldata' failed`（校正データ領域が無い）、px4io の `Failed to communicate with IO, abort` などの一連のエラー（IO コプロセッサを模擬していない）、`icm20689` と `ist8310` の `no instance started`（軽量版ボードで外しているチップ）。`fly.py` の出力にも `PX4: Failed to communicate with IO, abort.` が出ます。
  - 起動直後の `Arming denied: Resolve system health failures first`。推定器が安定するまでの数秒間に出ます。`fly.py` はその後アームします。QGC から飛ばすときは、数秒待ってからアームし直します。
  - `logs/athrill.err` の Gazebo の `Warning [Utils.cc:132] ... gz_frame_id` と `Log message truncated to fit 256 byte limit`（PX4 の x500 モデルの SDF によるもの）。
- PX4 の飛行ログ（ULog）は仮想 SD カードの `/fs/microsd/log/` の下に、仮想時計の日付のディレクトリで作られます。

## 確認結果

2026-12-15 に、空のディレクトリからこのページの手順どおりに実行しました（Business Pack は `925c887`、このページの WSL2 の記述を足す前の版）。

| | macOS arm64（Apple M2 Pro） | WSL2 Ubuntu 24.04（x86_64） |
| --- | --- | --- |
| `configure` / `fetch` / `build` / `prepare` | 364 / 6 / 27 / 73 秒 | 492 / 5 / 98 / 34 秒 |
| ディスク | 3.2 GB | 3.8 GB |
| `start` 後のビューア | HTTP 200 | HTTP 200 |
| ペーサー | `rtf=1.001 idle=100%` | `rtf=0.565〜0.567 idle=0〜1%` |
| `fly.py` | `PASS`（最後の 10 秒 2.48〜2.50 m、RTF 1.04） | `PASS`（最後の 10 秒 2.48〜2.50 m、RTF 0.61、40 秒のホバリングに実時間 88 秒） |
| `stop` | 全プロセス終了 | 全プロセス終了、ポート 8000 / 5760 の残りなし |

WSL2 では、Linux 向けのセンサーデバイス（`libhako_sensor_device_gz.so`）が回避策なしでビルド・使用されました。QGC からの飛行とブラウザの 3D 表示は、2026-11-29 の macOS での検証（Recipe YAML の `validation`）で確認済みです。今回はどちらの OS でも確認していません。

### `--udp`（Hawkeye）の確認（2026-12-15、macOS）

空のディレクトリから、ブランチ `claude/px4-hawkeye-option-6bb57b`（`6148550`）で実行しました（Apple M2 Pro、`configure` / `fetch` / `build` / `prepare` は 357 / 6 / 27 / 70 秒、3.2 GB）。

| | TCP（既定） | `--udp` |
| --- | --- | --- |
| `status` の `MAVLink:` | `TCP 127.0.0.1:5760` | `UDP to 127.0.0.1:19410 (Hawkeye), 127.0.0.1:14550 (QGroundControl)` |
| ビューア | HTTP 200 | HTTP 200 |
| `fly.py` | `PASS`（2.47〜2.49 m、RTF 1.00） | `PASS` 3 回（2.49〜2.51 m）、1 回は途中で停止（下記） |
| `stop` | プロセス、ポートの残りなし | プロセス、ポートの残りなし |

QGC の自動接続と、Hawkeye の画面そのものは、この版では確認していません。

### WSL2 での `--udp` の確認（2026-12-15）

Windows 11 の WSL2（Ubuntu 24.04、x86_64、`nat`）で、同じ `6148550` を実行しました。

| | TCP（既定） | `--udp` |
| --- | --- | --- |
| `fly.py` | `PASS`（2.48〜2.50 m、RTF 0.62） | `PASS`（2.50〜2.51 m、RTF 0.62） |
| ペーサー | `rtf=0.610 idle=0%` | `rtf=0.618 idle=0%` |

どちらもビューアは HTTP 200 で、`--udp` では WSL2 内の UDP 19410 で HEARTBEAT を受信しました。`stop` の後にプロセスとポートは残りませんでした。

Windows 側への UDP は箱庭ドローン版で確かめました。既定の `127.0.0.1` 宛ては 1 つも届かず、Windows 側のアドレス宛てにすると、UDP 19410 の受信プログラムに 25 秒で 355 パケット（HEARTBEAT 24 個を含む）が届き、返信への PX4 の応答も戻りました。Windows の `curl.exe` からビューアは HTTP 200、TCP 5760 でも MAVLink を受信しました。Windows 側の Hawkeye、QGC、ブラウザでの表示、UDP 14550、ミラーモードは確認していません。

### まれに途中で止まることがある（原因未特定）

2026-12-15 の macOS の試験で、Gazebo 版を `--udp` で起動した 4 回のうち 1 回、離陸直後にシミュレーション全体が止まりました（仮想時刻 36.13 秒で箱庭の時刻が進まなくなり、ビューアも QGC も動かなくなります）。残りの 3 回と、TCP の 1 回、箱庭ドローン版の TCP 1 回と UDP 2 回では起きていません。同じ Mac で UDP と TCP を交互に各 20 回、計 40 回繰り返しましたが、再発しませんでした。WSL2 では、この版の TCP と UDP、箱庭ドローン版の TCP と UDP、参照先を上げる前の Gazebo 版（TCP）を各 10 回、計 50 回繰り返しましたが、一度も止まりませんでした。再発していないため原因は未特定で、macOS だけで起きるのか、UDP や参照先の更新が関係するのかも分かっていません。`logs/pacer.out` の行が増えなくなったら、`stop` してから `start` し直してください。

## 制限

- WSL2 では、検証した PC で実時間に届きませんでした（RTF 約 0.6。2026-11-30 の検証でも 0.61〜0.65）。シミュレーション自体が遅く、ペーサーは待っていません。飛行の結果は同じですが、QGC の操作や表示は実時間より遅く進みます。Windows 側からの見方は [WSL2 から Windows 側の Hawkeye / QGC に送る](#wsl2-から-windows-側の-hawkeye--qgc-に送る) を参照してください。Windows ネイティブは対象外です。
- 模擬ボードは軽量版の Pixhawk 4 です。ICM-20689 は外しているので、IMU は BMI055 だけです。
- この手順で観察するのはソフトウェア上の飛行です。実機の性能を保証するものではありません。
- QGC 以外に二つ目の MAVLink クライアントを同時につなぐ設定（`MAVLINK_TCP_PORT2`）は、まだ動きません。

## 構成とライセンス

Recipe は Athrill STM32 を箱庭・JIT・tick skip 付きでビルドし、athrill-device の Gazebo 用センサーデバイスを pixi の gz-sim 10 環境でビルドします。部品の固定リビジョンは [Recipe YAML](../recipes/examples/athrill-pixhawk-px4-gazebo-x500-viewer.yaml) にあります。箱庭を使わないヘッドレスの実行手順は athrill-device の [board/gazebo/README.md](https://github.com/hakoniwalab/athrill-device/blob/main/board/gazebo/README.md) にあります。

- PX4 と PX4-gazebo-models は BSD 3-Clause です。 [PX4 のライセンス](https://github.com/PX4/PX4-Autopilot/blob/v1.17.0/LICENSE)
- Gazebo（gz-sim）は Apache 2.0 です。
- Athrill STM32 のターゲットは MIT、Athrill コアは TOPPERS ライセンスです。 [Athrill STM32 のライセンス](https://github.com/hakoniwalab/athrill-target-stm32/blob/main/LICENSE) · [TOPPERS ライセンス](https://www.toppers.jp/license.html)
