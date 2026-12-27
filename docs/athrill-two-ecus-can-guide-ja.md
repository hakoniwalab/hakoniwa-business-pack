# Athrill で 2 台の電子制御ユニットと Raspberry Pi 4 をつなぐ

## 何が見えるか

実機を用意せずに、車載の電子制御ユニット（ECU）が送った数値を、もう 1 台の ECU と Raspberry Pi 4 が受け取る様子を確認できます。Athrill は 3 台の動作を 1 つのプロセスで再現します。標準の実行を 2 回繰り返し、同じ結果になるかを自動で比べます。

2 台の ECU はどちらも RH850/F1x というマイクロコントローラーを使い、車載ソフトウェアの共通規格 AUTOSAR に沿ったオペレーティングシステム TOPPERS/ATK2 で動きます。ECU 1 が車載通信の規格 CAN（Controller Area Network）に従って、1 ずつ増える数値をフレームと呼ばれる単位で送ります。ECU 2 は受け取った値を表示します。

送信は仮想時間で 0.5 秒ごとです。15 秒の実行では、ECU 1 が 30 個の数値を送ります。

同じ CAN バスにつながった Raspberry Pi 4 では、Linux 上でロボット向けの通信基盤 ROS 2 が動きます。ROS 2 の 2 つのプログラム（ノード）が、トピックという名前付きの通信経路を通じて数値を渡します。画面表示を追加すると、Raspberry Pi 4 の画面で `rqt_graph` がこの関係を描きます。

```text
/raspi4/can_receiver  →  /can0/ecu1/count  →  /raspi4/count_display
```

## 用意するもの

- macOS または Linux のパソコン。初回はソースやパッケージを取得するためのインターネット接続が必要です。
- Git、Python 3.12 以降、Ruby、CMake 3.25 以降、C と C++ のコンパイラ。ターミナルで `python3`、`ruby`、`git`、`cmake`、`cc`、`c++` を使えるようにします。
- Docker。macOS では Docker Desktop を起動します。Linux では現在の利用者が Docker を使えるようにします。どちらも `linux/amd64` と `linux/arm64` の両方のコンテナを実行できる必要があります。
- パソコンと Docker の内部にそれぞれ 10 GB 以上の空き容量。これは事前検査の基準です。実際に使った量は、パソコン側が約 1.1 GB（画面を足すと約 3 GB）、Docker 側が約 6 GB でした。
- 画面を見る場合は、別の画面を表示する VNC（Virtual Network Computing）クライアントと、空いているポート 5987。macOS では標準の「画面共有」を使えます。

## 何をどこから取得するか

最初に GitHub から [hakoniwa-business-pack](https://github.com/hakoniwalab/hakoniwa-business-pack) を取得します。ここに手順、実行用のスクリプト、ROS 2 のノードが入っています。ライセンスは MIT です。

次に `recipe.py configure` が、同じ親フォルダーの下に次の 8 つのソースを置きます。取得する版は [デモの手順書（Recipe）](../recipes/examples/athrill-rh850-two-ecus-can.yaml) の `recipe_local_requirements` で指定しています。Git で取得する 9 件は、合わせて約 0.4 GB です。

| GitHub の取得元 | 用途 | ライセンス・確認先 |
| --- | --- | --- |
| toppers/athrill | Athrill の共通部分 | TOPPERS |
| toppers/athrill-target-rh850f1x | RH850/F1x の処理と CAN 通信 | TOPPERS |
| hakoniwalab/athrill-target-armv8a | Raspberry Pi 4 のプロセッサとボード | MIT、Arm の一部は BSD 3 条項 |
| hakoniwalab/athrill-arm-common | Arm の共通処理 | MIT |
| hakoniwalab/athrill-device | 周辺機器と CAN バス | MIT、一部は BSD 2 条項 |
| zherczeg/sljit | 実行中に命令を変換するためのライブラリ | BSD 2 条項 |
| yaml/libyaml | 設定ファイルの読み込み | MIT |
| toppers/hakoniwa-ecu-multiplay | TOPPERS/ATK2、通信処理、設定からコードを作るツールとサンプル | TOPPERS の利用条件と各ファイルの表示を確認 |

`fetch` は次のファイルを `work/recipes/athrill-two-ecus-can/downloads/` に保存します。先に一覧を表示し、圧縮ファイルはバイト数と SHA-256 という照合用の値を検査します。Linux は指定した版と一致するか確認します。

| 取得するもの | 取得元 | 大きさ | ライセンス |
| --- | --- | ---: | --- |
| RH850 用のコンパイラ `athrill-gcc-package.tar.gz` | [GitHub の toppers/athrill-gcc-v850e2m v1.1](https://github.com/toppers/athrill-gcc-v850e2m/releases/download/v1.1/athrill-gcc-package.tar.gz) | 236,202,431 バイト | GPL |
| 設定を変換する `cfg` 1.9.7 | [GitHub の mitsut/cfg](https://github.com/mitsut/cfg/releases/download/1.9.7/cfg-1.9.7-x86_64-unknown-linux-gnu.tar.gz) | 20,569,162 バイト | TOPPERS |
| Linux の基本コマンド集 BusyBox 1.36.1 | [busybox.net](https://busybox.net/downloads/busybox-1.36.1.tar.bz2) | 2,525,473 バイト | GPL 2.0 |
| Raspberry Pi 用 Linux のソース `linux.git` | [GitHub の raspberrypi/linux](https://github.com/raspberrypi/linux.git) | 約 275 MB | GPL 2.0 |

Docker は `doctor` で Ubuntu 24.04 のイメージを、`build` で Ubuntu 24.04 と ROS 2 Jazzy のイメージを取得します。イメージはコンテナの実行に使うファイル一式です。ビルド中に Ubuntu と ROS 2 の配布元から `apt` でコンパイラやライブラリも取得します。転送量は、標準の実行までが約 0.6 GB、画面表示用のパッケージを追加する分が約 0.15 GB です。ROS 2 には Apache 2.0 や BSD など、Ubuntu のパッケージにはそれぞれのライセンスが適用されます。

## 空のフォルダーから実行する

以下は同じターミナルで上から順に実行します。途中でエラーが出たら、次の手順へ進む前に「うまくいかないとき」を参照してください。

### 1. 作業場所を作る

新しいフォルダーを作り、そこに Business Pack を取得します。以降のコマンドは `hakoniwa-business-pack` の中で実行します。

```sh
mkdir athrill-can-demo
cd athrill-can-demo
git clone https://github.com/hakoniwalab/hakoniwa-business-pack.git
cd hakoniwa-business-pack
python3 --version
ruby --version
cmake --version
```

### 2. 環境を調べる

```sh
python3 tools/recipe/athrill_two_ecus_can.py doctor
```

すべての行が `OK` なら次へ進みます。`disk space` はパソコンの空き、`Docker disk space` はコンテナから見える空きです。

### 3. ソースとビルド用のファイルをそろえる

```sh
python3 tools/recipe.py configure --recipe recipes/examples/athrill-rh850-two-ecus-can.yaml
python3 tools/recipe/athrill_two_ecus_can.py fetch
```

`configure` は 8 つのソースを Business Pack の隣に置きます。`fetch` をもう一度実行すると、保存済みのファイルを検査して再利用します。

### 4. 3 台分のプログラムを作る

通常はこのまま進めます。公式の AUTOSAR 定義ファイルを使う権利があり、その定義で入力を検査する場合は、先に `work/recipes/athrill-two-ecus-can/downloads/schema/` を作り、`AUTOSAR_4-0-3_STRICT.xsd` と `xml.xsd` の両方を置いてください。

```sh
python3 tools/recipe/athrill_two_ecus_can.py build
ls work/recipes/athrill-two-ecus-can/parts
```

初回は、Apple シリコンの Mac で約 14 分かかりました。`parts` に次の 7 個のファイルがあれば、実行に必要な部品がそろっています。

- `athrill3` は RH850 対応のエミュレーターです。`athrill-cpu-armv8a.so` と `athrill_device_bus.so` は Raspberry Pi 4 のプロセッサと共通のバスを追加します。
- `ecu1.elf` と `ecu2.elf` は 2 台の ECU で動くプログラムです。
- `linux.elf` は Linux と ROS 2 のノードを含む起動用ファイル、`board.dtb` は Raspberry Pi 4 の機器構成です。

RH850 用の `athrill3` だけを作り直すときは `build rh850`、プロセッサとバスの部品も作り直すときは `build athrill` を使います。RH850 版だけを最初から作る手順は [ビルド用の Recipe](../recipes/examples/athrill-rh850-build.yaml) にあります。

### 5. 同じ条件で 2 回実行する

```sh
python3 tools/recipe/athrill_two_ecus_can.py run --runs 2
```

各回は仮想時間で 15 秒間動き、自動で終了します。2 回で約 15 秒かかりました。最後に `PASS: 2 runs, all the same` と出れば、数値の順序と 3 台分の記録の一致を確認できました。各回の `Run:` に続くフォルダー名を控えておきます。

## Raspberry Pi 4 の画面を見る

画面を見たいときだけ、追加のディスクイメージ `parts/root.img` を作ります。Apple シリコンの Mac で約 1 分半かかりました。

```sh
python3 tools/recipe/athrill_two_ecus_can.py build screen
python3 tools/recipe/athrill_two_ecus_can.py run --screen --real-time
```

画面付きの実行は仮想時間で 45 秒間です。`--real-time` は仮想時間を実際の時計に合わせる設定です。実行中に別のターミナルを開き、macOS なら次を実行します。

```sh
open vnc://localhost:5987
```

Linux では VNC クライアントで `localhost:5987` に接続します。起動後に `rqt_graph` が 2 つのノードとその間のトピックを表示します。実行が終わると接続も閉じます。画面を見逃しても、その回のフォルダーに保存された `graph.png` を開けます。

## 結果の読み方

`work/recipes/athrill-two-ecus-can/runs/` の下に、実行ごとに別のフォルダーができます。最初に `Run:` で表示された場所を開きます。

| ファイル | 確認する内容 |
| --- | --- |
| `ecu1.txt` | `[SW-C1] !! :` に続く送信値が 1 ずつ増えます。 |
| `ecu2.txt` | `[SW-C2] !! :` に続く受信値を見ます。最初の 1 行は受信前の値です。 |
| `linux.txt` | `CAN 0x002 from ECU 1:` は受信した値、`/can0/ecu1/count:` は ROS 2 の受け手が表示した値です。 |
| `athrill.txt` | 起動時の設定やエラー、終了時の時計の値を調べます。 |
| `graph.png` | 画面付きの実行で保存された通信の図です。 |

`0x002` はこのサンプルで ECU 1 の数値に割り当てた識別番号です。送信元は ECU の設定で決まります。Raspberry Pi 4 は ROS 2 の受け手が準備できてから受信を始めるため、先頭の数値を取り逃します。終了時には最後の 1 件が届く前に止まることもあります。

検査プログラムは ECU 2 の受信値が送信順に並んでいるか、Linux で受信した値が送信列の末尾とつながるか、トピックの値が受信値と合うかを調べます。2 回の比較対象は `ecu1.txt`、`ecu2.txt`、`linux.txt` の全内容です。

## うまくいかないとき

- **Docker が起動しない、片方の種類だけ失敗する**。Docker の起動と利用権限を確認します。Docker Desktop では異なるプロセッサ向けの実行設定を、Linux では `binfmt` と QEMU による命令の変換設定を確認します。Ubuntu のイメージを取得できることも確認してください。
- **`apt` が `At least one invalid signature was encountered` と表示する**。Docker 内の空き容量不足でもこのエラーが出ます。`doctor` で空きを確認し、Docker Desktop のディスク上限を増やすか、不要と判断したイメージやビルドのキャッシュを自分で削除します。`doctor` は検査だけを行います。
- **取得したファイルの大きさや照合値が違う**。`downloads/` の該当ファイルを別の場所に移し、`fetch` をやり直します。ソースの版が違う場合は、専用の空フォルダーからやり直すか、正しい版の場所を Recipe にある環境変数で指定します。
- **ECU のビルドで定義ファイルが見つからない**。`downloads/schema/` がある場合は 2 ファイルとも必要です。代替ファイルを使う場合は、手元のファイルを保管したうえでフォルダーごと別の場所に移します。
- **組み立て中に `unable to open primary document entity` と出る**。設定を変換する `cfg` が、公式の AUTOSAR 定義ファイルを見つけられないという知らせです。標準の手順では入れないので、そのまま進みます。
- **組み立て中に `Architecture mismatch with previous modules` と出る**。コンパイラに付属するライブラリが、古い世代の同じ系列のプロセッサ向けに作られているためです。動作に影響はありません。
- **`athrill.txt` に `search_region:not found error:addr=0xfe00b000` が 1 行ある**。Linux の起動中に、周辺機器だけの区画を普通のメモリとして読めるか調べた跡です。動作に影響はありません。
- **`FAILED` が出る**。最初に `athrill.txt` のエラーを確認し、次に `ecu1.txt`、`ecu2.txt`、`linux.txt` の順でどこまで値が届いたかを見ます。Linux の起動に時間がかかる場合は `python3 tools/recipe/athrill_two_ecus_can.py run --seconds 30 --runs 2` で仮想時間を延ばします。
- **画面が出ない**。ポート 5987 を使っている別のプログラムがないか確認します。実行が終わった場合は再実行して、起動中に接続します。`linux.txt` で `rqt_graph:` と `/can0/ecu1/count -> /raspi4/count_display` を探します。画面の準備が間に合わない場合は `python3 tools/recipe/athrill_two_ecus_can.py run --screen --real-time --seconds 90` で時間を延ばします。

## すべて片付ける

残したい記録や公式の定義ファイルを先に別の場所にコピーします。Docker を起動した状態で次を実行します。

```sh
python3 tools/recipe/athrill_two_ecus_can.py clean --downloads
cd ../..
```

この操作でデモ用の 4 つの Docker イメージ、Linux のビルドに使う保存領域、`build/`、`parts/`、`downloads/` が消えます。`downloads/` に置いた公式ファイルも対象です。記録とソースは残ります。

最後に、今回作った `athrill-can-demo` の中身を確認し、フォルダーごと削除します。これで記録と 9 件のソースも片付きます。Docker が共有する元のイメージやビルドのキャッシュは、ほかの作業で使っていないものだけを Docker 側で削除してください。

## この例で確認できる範囲

- プログラムが動き、値が順に届くことを確かめるための機能エミュレーションです。実機と同じ時間で処理が終わることや、CAN の各ビットの送信時間、バス上のエラーは検証できません。
- 標準では、コード生成ツールが公式の AUTOSAR 定義の代わりに `ecu/schema-stand-in.xsd` を使います。この代替ファイルはどんな内容も受け入れるため、入力が AUTOSAR の定義に従っているかは検査されません。公式の 2 ファイルを使う場合は、ビルド時に `Using official AUTOSAR schema files` と表示されることを確認します。
- 作ったプログラムやディスクイメージは自分で使うためのものです。複数のライセンスの部品が含まれるため、ほかの人に渡す前にそれぞれの利用条件を確認してください。
