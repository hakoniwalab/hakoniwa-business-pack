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

画面なしで速さを比べた結果は [物理演算が Gazebo のときと箱庭ドローンのときの速さ](athrill-px4-physics-speed-ja.md) にあります。

## 準備

- Apple silicon Mac（**macOS 27.2 以降**。箱庭ドローン v5.2.0 の mac 用ライブラリがこのバージョンを必要とします）、または Windows 11 の WSL2（Ubuntu 24.04、x86_64）で、Git、curl、Python 3.12 以上、CMake、C/C++ コンパイラを用意します。初回はソースとリリースファイルを取得するためネット接続が必要です。空き容量は macOS、WSL2 とも約 1.4 GB 使います。`python3 --version` でバージョンを確認してください。 [Business Pack の入門手順](getting-started-ja.md)
- 箱庭ドローン v5.2.0 の公開バイナリ（無償版）を使います。**非商用ライセンス**です。個人利用、研究・教育、非商用の研究開発などに限られ、商用利用には別途ライセンス（Hakoniwa Drone PRO）が必要です。実行前に、利用目的がその範囲に入ることを確認してください。 [箱庭ドローンのライセンス（日本語）](https://github.com/toppers/hakoniwa-drone-core/blob/v5.2.0/LICENSE-ja.md)
- 箱庭ドローンのインストールは不要です。Recipe が GitHub のリリースから mac.zip（WSL2 では lnx.zip）を取得し、SHA-256 を確認して Workspace の中に展開します。sudo、GPU、Docker、ROS も不要です。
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

| コマンド | 内容 | macOS（Apple M2 Pro） | WSL2（Ubuntu 24.04） |
| --- | --- | --- | --- |
| `configure` | Business Pack Foundation（箱庭コア）をビルドし、部品のソースを取得します | 約 6 分 | 約 8 分 |
| `fetch` | athrill-target-stm32 v0.5.0 の PX4 ELF と箱庭ドローン v5.2.0 の mac.zip（WSL2 では lnx.zip）を取得し、SHA-256 を確認して展開します | 数秒 | 数秒 |
| `build` | `athrill3`（箱庭・JIT・tick skip 付き）と in-process センサーデバイスをビルドします | 約 10 秒 | 約 20 秒 |
| `prepare` | PX4 を一度起動して x500 のパラメーターを模擬 F-RAM に保存します | 約 30 秒 | 約 30 秒 |

時間は空の状態からの一例です。`configure` のほとんどは初回の Foundation ビルドで、PC によって変わります。`build` では Athrill のソースのコンパイラ警告（`-Wsign-compare` や `printf` の書式）がいくつか出ますが、問題ありません。

`python3 tools/recipe/athrill_pixhawk.py doctor px4-hakoniwa-viewer` で、Foundation と各部品が揃っているかを確認できます。

## 飛ばす

1. シミュレーションを起動します。Athrill（PX4 と箱庭ドローン）、ペーサー、WebBridge、ビューアがバックグラウンドで起動し、見る場所が表示されます。

   ```bash
   python3 tools/recipe/athrill_pixhawk.py start px4-hakoniwa-viewer
   ```

2. ブラウザで表示されたアドレスを開き、**Connect** を押します。
3. QGC の Application Settings → Comm Links で、TCP `127.0.0.1` ポート `5760` のリンクを追加して接続します。PX4 の準備ができたら離陸し、地図上の地点へ移動させます。ブラウザの 3D ビューが飛行に追従します。この TCP ポートには一つのクライアントしかつなげません。Hawkeye と QGC を同時に使うときは `--udp` で起動します（[Hawkeye で見る](#hawkeye-で見るブラウザと並べて)）。

4. 終わったら停止します。

   ```bash
   python3 tools/recipe/athrill_pixhawk.py stop px4-hakoniwa-viewer
   ```

### QGC を使わずに確認する

athrill-target-stm32 の `fly.py` が、アーム、2.5 m への離陸、40 秒のホバリングを行い、最後の 10 秒が 2.5 m ± 0.3 m に収まれば `PASS` を出します。`start` の後、QGC をつながずに Business Pack のルートで実行します。`configure` が Foundation の Python に入れた `pymavlink` を使います。

```bash
work/foundation/install/python/bin/python ../athrill-target-stm32/examples/px4-hakoniwa/fly.py
```

`--udp` で起動したときは、QGC を閉じて、QGC 用の UDP ポートを引数に渡します。Hawkeye は開いたままで構いません。

```bash
work/foundation/install/python/bin/python ../athrill-target-stm32/examples/px4-hakoniwa/fly.py udpin:127.0.0.1:14550
```

## 見えるもの

### ブラウザの 3D ビュー

`http://127.0.0.1:8000/index.html?viewerConfigPath=/config/viewer-config-disturb-x500.json` を開き、**Connect** を押すと、地上の x500 が表示されます。描画は hakoniwa-threejs-drone です。

### Hawkeye で見る（ブラウザと並べて）

PX4 が送る MAVLink を [Hawkeye](https://github.com/PX4/Hawkeye) で受けて、ファームウェアが推定している機体を見られます。ブラウザの 3D ビューはそのまま使えるので、二つを並べます。

1. Hawkeye v0.5.0 以降を入れます。macOS では次を実行します。ほかの OS は [Hawkeye のインストール手順](https://px4.github.io/Hawkeye/installation) を見てください。

   ```bash
   brew install PX4/px4/hawkeye
   ```

2. 起動中なら `stop` してから、`--udp` を付けて起動します。PX4 の MAVLink（TELEM1）は、TCP 5760 で待ち受ける代わりに、UDP で `127.0.0.1:19410`（Hawkeye）と `127.0.0.1:14550`（QGC）へ送られます。

   ```bash
   python3 tools/recipe/athrill_pixhawk.py start px4-hakoniwa-viewer --udp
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
python3 tools/recipe/athrill_pixhawk.py start px4-hakoniwa-viewer --udp "$W@19410" --udp "$W@14550"
```

アドレスは Windows の再起動などで変わるので、毎回調べます。届かないときは、Windows ファイアウォールで受信側のアプリ（Hawkeye、QGC）への受信が許可されているかを確かめてください。ミラーモード（`mirrored`）では `--udp` だけで届くはずですが、確認していません。

ブラウザのビューア（`127.0.0.1:8000`）と、`--udp` なしのときの TCP `127.0.0.1:5760` は、NAT のままでも Windows 側から届きます。

### ログ

- `--udp` で起動しても、`logs/athrill.out` の起動行には `connect to TCP 127.0.0.1:5760` と出ます（`run.sh` の固定の表示です）。実際の接続は、その後の `UART2 UDP: bound ... sending to ...` の行か `status` で確かめます。
- PX4 のコンソールは `work/recipes/athrill-pixhawk-px4-hakoniwa-x500-viewer/logs/athrill.out` に出ます。`tail -f` で追えます。
- 速度は `logs/pacer.out` に 2 秒ごとに出ます。`rtf` はシミュレーション時間と実時間の比で、`1.000` が実時間です。`idle` が 100% 近ければ、シミュレーションはもっと速く走れるのをペーサーが実時間に抑えています。`idle` が 0% 近くで `rtf` が 1 を下回るなら、その PC ではシミュレーションが実時間に追いつけていません。
- `logs/web_bridge.err` の `[monitor][error] runtime init failed: mux open error=8` は、この Recipe で使わない WebBridge のモニター機能のもので、3D ビューには影響しません。
- 次のログは模擬ボードの構成によるもので、飛行には影響しません。
  - PX4: `ERROR [bsondump] open '/fs/mtd_caldata' failed`（校正データ領域が無い）、px4io の `Failed to communicate with IO, abort` などの一連のエラー（IO コプロセッサを模擬していない）、`ist8310: no instance started`（外付けコンパスの位置にチップが無い）。
  - 静止中の `MAG #0 failed: STALE!`。機体の磁気センサーのノイズが IST8310 の分解能より小さく、静止中は値が変わらないためです。アームと離陸は止めません。
  - 起動直後に `Arming denied: Resolve system health failures first` が出ることがあります。推定器が安定するまでの数秒間です。`fly.py` はその後アームします。QGC から飛ばすときは、数秒待ってからアームし直します。
  - `logs/athrill.err` の `WARNING: invalid sea-level atmosphere; keeping previous values`（箱庭ドローンの機体設定の読み込み時）と、各ログの `Warning: Log message truncated to fit 256 byte limit.`。
- PX4 の飛行ログ（ULog）は仮想 SD カードの `/fs/microsd/log/` の下に、仮想時計の日付のディレクトリで作られます。

## 確認結果

2026-12-15 に、空のディレクトリからこのページの手順どおりに実行しました（Business Pack はこの Recipe を追加したブランチの `be8ebc9` と `4c9c253`）。

| | macOS arm64（Apple M2 Pro、macOS 27.2.1） | WSL2 Ubuntu 24.04（x86_64） |
| --- | --- | --- |
| `configure` / `fetch` / `build` / `prepare` | 363 / 9 / 12 / 28 秒 | 493 / 7 / 17 / 30 秒 |
| ディスク | 1.3 GB | 1.3 GB（実行後 1.4 GB） |
| `start` 後のビューア | HTTP 200 | HTTP 200 |
| ペーサー | `rtf=1.001〜1.003 idle=100%` | `rtf=0.90〜0.94 idle=0〜1%` |
| `fly.py` | `PASS`（最後の 10 秒 2.48〜2.49 m、RTF 1.01） | `PASS`（最後の 10 秒 2.49〜2.50 m、RTF 0.97、40 秒のホバリングに実時間 43 秒） |
| `stop` | 全プロセス終了、ポート 5760 / 8000 / 8765 の残りなし | 全プロセス終了、ポート 5760 / 8000 / 8765 の残りなし |

macOS では、`fly.py` の後にブラウザのビューアで **Connect** を押し、高度約 2.7 m（機体原点の高さ 0.21 m を含む）でホバリングする x500 が描かれることを確認しました。QGC からの飛行は、どちらの OS でもまだ確認していません。

WSL2 では、検証した PC で実時間をわずかに下回りました（RTF 約 0.9。ペーサーは待っていません）。Gazebo 版の同じ PC での RTF 0.6 より速く、飛行の結果は同じです。

### `--udp`（Hawkeye）の確認（2026-12-15、macOS）

空のディレクトリから、ブランチ `claude/px4-hawkeye-option-6bb57b`（`6148550`）で実行しました（Apple M2 Pro、`configure` / `fetch` / `build` / `prepare` は 361 / 7 / 12 / 30 秒、1.3 GB）。

| | TCP（既定） | `--udp` |
| --- | --- | --- |
| `status` の `MAVLink:` | `TCP 127.0.0.1:5760` | `UDP to 127.0.0.1:19410 (Hawkeye), 127.0.0.1:14550 (QGroundControl)` |
| ビューア | HTTP 200 | HTTP 200 |
| `fly.py` | `PASS`（2.48〜2.49 m、RTF 1.05） | `PASS` 2 回（2.48〜2.51 m、RTF 1.00 と 1.05） |
| `stop` | プロセス、ポートの残りなし | プロセス、ポートの残りなし |

UDP 19410 では PX4 の HEARTBEAT を受信しました。Hawkeye 0.5.0 は起動しただけでつながり（コンソールに `Connected to system 1 (type 2)`）、開いたまま `fly.py` が UDP 14550 で `PASS` しました。同じ飛行の後、ブラウザのビューアは高さ 2.72 m でホバリング中の値を示しました。Hawkeye の画面の見え方と、QGC の自動接続は確認していません。

### WSL2 での `--udp` の確認（2026-12-15）

Windows 11 の WSL2（Ubuntu 24.04、x86_64、`nat`）で、同じ `6148550` を実行しました。

`configure` / `fetch` / `build` / `prepare` は 527 / 8 / 19 / 33 秒、1.3 GB でした。

| | TCP（既定） | `--udp` |
| --- | --- | --- |
| `fly.py` | `PASS`（2.48〜2.49 m、RTF 1.02） | `PASS`（2.49〜2.50 m、RTF 1.06） |
| ペーサー | `rtf=0.976 idle=1%` | `rtf=1.002 idle=100%` |

どちらもビューアは HTTP 200 で、`--udp` では WSL2 内の UDP 19410 で HEARTBEAT を受信しました。`stop` の後にプロセスとポートは残りませんでした。

Windows 側への UDP は箱庭ドローン版で確かめました。既定の `127.0.0.1` 宛ては 1 つも届かず、Windows 側のアドレス宛てにすると、UDP 19410 の受信プログラムに 25 秒で 355 パケット（HEARTBEAT 24 個を含む）が届き、返信への PX4 の応答も戻りました。Windows の `curl.exe` からビューアは HTTP 200、TCP 5760 でも MAVLink を受信しました。Windows 側の Hawkeye、QGC、ブラウザでの表示、UDP 14550、ミラーモードは確認していません。

Gazebo 版では、まれに途中で止まる現象を 1 回確認しています（[原因未特定](athrill-px4-gazebo-guide-ja.md#まれに途中で止まることがある原因未特定)）。この版では起きていませんが、試した回数は macOS で TCP 1 回と UDP 2 回、WSL2 で TCP 11 回と UDP 11 回です。

## 制限

- macOS では箱庭ドローン v5.2.0 の mac 用ライブラリが macOS 27.2 以降を必要とします。それより前の macOS では動きません。
- Windows ネイティブは対象外です（WSL2 の Ubuntu を使います）。Windows ネイティブで Hawkeye だけを使う別の Recipe が [こちら](athrill-px4-hawkeye-guide-ja.md) にあります（未検証）。WSL2 では、検証した PC で RTF 約 0.9 と実時間をわずかに下回りました。Windows 側からの見方は [WSL2 から Windows 側の Hawkeye / QGC に送る](#wsl2-から-windows-側の-hawkeye--qgc-に送る) を参照してください。
- 模擬ボードは Pixhawk 4 です。モーターは FMU 出力の PWM で駆動します。DShot の ESC やモーター停止の模擬は、athrill-target-stm32 の [docs/dshot.md](https://github.com/hakoniwalab/athrill-target-stm32/blob/main/docs/dshot.md) と Athrill Studio の Recipe（`athrill-studio-px4-motor-fault`）にあります。
- この手順で観察するのはソフトウェア上の飛行です。実機の性能を保証するものではありません。
- 箱庭ドローンの機体はプロセスの中にあるので、MuJoCo のビューアや、別のプロセスの箱庭アセットとしての機体は使いません。2 アセット構成（箱庭ドローンの機体サービスを別プロセスで動かす）は Recipe `athrill-pixhawk-px4-hakoniwa-x500` です。

## 構成とライセンス

Recipe は Athrill STM32 を箱庭・JIT・tick skip 付きでビルドし、athrill-device の in-process センサーデバイス（`libhako_sensor_device_inproc_motor`。機体の姿勢を箱庭 PDU に出す版）を Foundation の箱庭コアと箱庭ドローン v5.2.0 に対してビルドします。実行は athrill-target-stm32 の `examples/px4-hakoniwa/run.sh` で、機体の設定は箱庭ドローンの `config/drone/x500-athrill-px4` です。部品の固定リビジョンは [Recipe YAML](../recipes/examples/athrill-pixhawk-px4-hakoniwa-x500-viewer.yaml) にあります。箱庭を使わない実行手順は athrill-target-stm32 の [docs/hakoniwa.md](https://github.com/hakoniwalab/athrill-target-stm32/blob/main/docs/hakoniwa.md#in-process) と [クイックスタート](https://github.com/hakoniwalab/athrill-target-stm32/blob/main/docs/px4-hakoniwa-quickstart.md) にあります。

- 箱庭ドローン v5.2.0（hakoniwa-drone-core の公開バイナリ）は非商用ライセンスです。 [ライセンス（日本語）](https://github.com/toppers/hakoniwa-drone-core/blob/v5.2.0/LICENSE-ja.md)
- PX4 は BSD 3-Clause です。 [PX4 のライセンス](https://github.com/PX4/PX4-Autopilot/blob/v1.17.0/LICENSE)
- MuJoCo は Apache 2.0 です。
- Athrill STM32 のターゲットは MIT、Athrill コアは TOPPERS ライセンスです。 [Athrill STM32 のライセンス](https://github.com/hakoniwalab/athrill-target-stm32/blob/main/LICENSE) · [TOPPERS ライセンス](https://www.toppers.jp/license.html)
