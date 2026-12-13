# QEMU 連携のサンプル：RX のファームウェアを箱庭のアセットにする

QEMU で動く RX マイコンのファームウェアを、箱庭のアセットとしてほかのシミュレータとつなぐサンプルです。
Recipe は [`recipes/examples/qemu-rx-hakoniwa.yaml`](../recipes/examples/qemu-rx-hakoniwa.yaml) です。

この文書でできるようになることは、次の二つです。

| デモ | 何を確かめるか | つながるもの |
| --- | --- | --- |
| プラントの決定性テスト | 同じ入力なら、何度動かしても同じ結果になること。参照モデルとも一致すること | RX のベアメタルのゲスト（P 制御）と、C で書いたプラント |
| TurtleBot3 のライントレース | ファームウェアの制御で、MuJoCo の TurtleBot3 が楕円のコースを 1 周すること | RX の Rust のゲスト（PD 制御）と、MuJoCo の TurtleBot3 |

QEMU 側の部品は、CDEF-inc が公開しているものを使います。

- [CDEF-inc/qemu](https://github.com/CDEF-inc/qemu)：箱庭のアセットになる MMIO デバイス（`hakoniwa-asset`）を足した QEMU
- [hakoniwalab/hakoniwa-qemu](https://github.com/hakoniwalab/hakoniwa-qemu)：ゲスト、プラント、ブリッジ、PDU の定義、試験（CDEF-inc/hakoniwa-qemu の fork。Recipe はこちらを使います）
- [CDEF-inc/rx-rust](https://github.com/CDEF-inc/rx-rust)：RX 向けの Rust のツールチェーン

Business Pack は、これらと箱庭の部品（Core、MuJoCo のロボット、Launcher、実時間のペーサー）を、
決まった版で組み合わせて再現できるようにします。

## 1. つなぎ方の考え方

### 1.1 ファームウェアからは、ただのメモリに見える

ゲストのファームウェアは、決まった番地（このサンプルでは `0xe00000`）の MMIO レジスタを読み書きするだけです。
箱庭のことは知りません。QEMU に足したデバイスが、その読み書きを箱庭の PDU（共有メモリ上のデータ）につなぎます。

```text
RX のファームウェア ──MMIO──▶ QEMU の hakoniwa-asset デバイス ──PDU──▶ 箱庭 Core ◀──PDU── ほかのアセット
   （STEP レジスタ、入力、出力）       （箱庭のアセットとして登録）        （共有メモリ）       （プラント、ブリッジ、MuJoCo）
```

- ファームウェアが STEP レジスタに書くと、1 ステップ進みます。
- 入力と出力の PDU は、それぞれ 256 バイトまでです。
- 実機向けのファームウェアを書き換えずに、入出力の番地だけで箱庭とつなげられます。これが、この方式の良いところです。

### 1.2 時間は QEMU の命令数で進める

QEMU は `-icount` を `sleep=off` で使って動かします。時間は、実行した命令の数で進みます。
PC の速さや負荷で、ゲストの時間の進み方が変わることはありません。

1 ステップのやりとりは、二つの段に分かれています。

1. ゲストとほかのアセットが、それぞれ出力を書く
2. 全員が書き終わってから、それぞれ入力を読む

書く段と読む段の間で全員がそろうので、誰が先に動いても結果は同じになります。
そのかわり、相手の出力が届くのは次のステップになり、1 ステップ分の遅れが入ります。
決定性テストの参照モデル（`test/model.py`）も、この遅れを含めて計算しています。

| デモ | ゲストの 1 ステップ | icount shift | 箱庭の刻み | 時間を進めるもの |
| --- | --- | --- | --- | --- |
| プラント | 1000 µs | 4 | 500 µs（書く段と読む段） | プラントが持つ Conductor。全速で回す |
| ライントレース | 10000 µs | 7 | 5000 µs（ブリッジ）、1000 µs（MuJoCo） | ブリッジが持つ Conductor。実時間のペーサーが実時間に合わせる |

### 1.3 ライントレースのつなぎ

ライントレースでは、ブリッジ（`linetrace-bridge`）が間に入ります。

- MuJoCo の TurtleBot3 の位置から、床のテープの反射の強さを計算して、ゲストに渡します（ライントレースのセンサーの代わり）
- ゲストの出した走行の指令を、TurtleBot3 のゲームパッドの指令の PDU に書きます
- 実時間に合わせるのは、Urban の実時間のペーサーだけです。TurtleBot3 は自分で実時間を待たないようにしています
  （`HAKO_TB3_DISABLE_REALTIME_PACING=1`）

## 2. WSL2（Ubuntu 24.04）で動かす

この章では、x86-64 の Windows 上の WSL2（Ubuntu 24.04）で、次の 3 つを順に確かめます。

- RX のツールチェーンを用意する
- レシピ `recipes/examples/qemu-rx-hakoniwa.yaml` をビルドする
- プラントの決定性の確認（smoke determinism）と、TurtleBot3 のライントレースを動かす

コマンドはすべて WSL2 の bash で打ちます。この章のとおりに打って通ることを、2026-12-13 に WSL2（Ubuntu 24.04、22 コア）で確かめました。

### 2.1 前提のパッケージ

```bash
sudo apt install -y build-essential git cmake ninja-build pkg-config \
  libglib2.0-dev libpixman-1-dev zlib1g-dev python3.12 python3.12-venv ruby \
  libboost-dev libglfw3-dev libgl1-mesa-dev \
  patch bison flex libgmp-dev libmpfr-dev libmpc-dev curl xz-utils
```

- 1 行目と 2 行目は、プラントに要るパッケージです。
- 3 行目は、ライントレース（MuJoCo の TurtleBot3）に要るパッケージです。
- 4 行目は、RX GCC のビルド（2.3）に要るパッケージです。

### 2.2 リポジトリを並べる

作業フォルダ（以下 `$WORK`）の下に、3 つのリポジトリを横に並べます。ほかの依存リポジトリは、2.4 の configure が同じ場所に自動で clone します。

```bash
export WORK=$HOME/qemu-rx
mkdir -p "$WORK" && cd "$WORK"
git clone -b feat/qemu-rx-recipe https://github.com/hakoniwalab/hakoniwa-business-pack.git
git clone https://github.com/hakoniwalab/hakoniwa-qemu.git
git -C hakoniwa-qemu checkout 1123a648b239a66e6ee9782b5087cff001cc1335
git clone https://github.com/CDEF-inc/rx-rust.git
git -C rx-rust checkout 41e6f7dec29c7b04dba1f0f6cf16ad2c1458db72
```

hakoniwa-qemu と rx-rust の版は、レシピが指定している版です。違う版だと、2.4 の plan で止まります。

### 2.3 RX のツールチェーンを用意する

用意するのは次の 2 つです。

- RX Rust：ライントレースのゲストをビルドするのに使います。Linux 用は、ビルド済みのものを取ってきます。
- GNU RX GCC：bare-metal のゲストと、ライントレースのリンクに使います。ソースからビルドします。

```bash
cd "$WORK/hakoniwa-qemu"
python3.12 tools/hako.py toolchain fetch --build-dir "$PWD/build/toolchains"
python3.12 tools/hako.py toolchain build --build-dir "$PWD/build/toolchains" --rx-rust-root ../rx-rust
```

- `fetch` は、RX Rust のアーカイブ（`toolchain-2026-11-18`）を取ってきます。sha256 を確かめてから、`build/toolchains/rx-toolchain-x86_64-linux/` に展開します。展開先がすでにあると、「`output already exists`」と出て止まります。`fetch` が一度通っていれば、打ち直す必要はありません。
- `build` が「`<urlopen error [Errno 101] Network is unreachable>`」で止まったら、ダウンロードの失敗です。`build` の行だけをもう一度打ってください。
- `build` は、GCC 14.2.0 と Binutils 2.43 をソースからビルドします。最後に「`rx-elf-gcc (GCC) 14.2.0`」と「`Set toolchains.rx_gcc to .../rx-gnu/install/bin/rx-elf-gcc`」が出れば成功です。
- この警告は出てよい：`build` のログには、`warning` を含む行が 75 行ほど出ます。どれも GCC と Binutils のソースから出るもので、この手順では直せません。主なものは `-Wformat-security`（23 行）、`-Wunused-result`（14 行）、`-Wimplicit-fallthrough`（4 行）、`configure: WARNING`（2 行）です。

このあとの手順のために、2 つの環境変数を設定します。新しいシェルを開いたら、もう一度設定してください。

```bash
export RX_TOOLCHAIN=$WORK/hakoniwa-qemu/build/toolchains/rx-toolchain-x86_64-linux
export RX_GCC=$WORK/hakoniwa-qemu/build/toolchains/rx-gnu/install/bin/rx-elf-gcc
```

`RX_TOOLCHAIN` を設定しないと、ライントレースは「使えない（unavailable）」と表示され、プラントだけをビルドします。

### 2.4 レシピをビルドする

レシピのコマンドは、`tools/workspace.py run --` を通して打ちます。通さずに打つと、「`Hakoniwa Workspace is not active`」という WARNING が出ます。

```bash
cd "$WORK/hakoniwa-business-pack"
recipe=recipes/examples/qemu-rx-hakoniwa.yaml
python3.12 tools/workspace.py run -- python tools/recipe.py plan --recipe "$recipe"
python3.12 tools/workspace.py run -- python tools/recipe.py configure --recipe "$recipe"
```

- `plan` は、何を clone し、何をビルドするかを表示するだけです。初めてのときは、`Foundation status: NEEDS_BUILD` と出ます。
- `configure` は次のことをします。足りない依存リポジトリを `$WORK` の下に clone する、Foundation をビルドする、レシピの Python パッケージを入れる、QEMU を configure する。最後に、すべての行が `[SATISFIED]` になれば成功です。
- この警告は出てよい：`configure` のログに `warning` を含む行は出ません（0 行）。

次に、ライントレースのゲストが使う Rust の依存を、ロックファイルどおりに取ってきます。この手順はネットワークを使います。

```bash
BUILD_DIR=$WORK/hakoniwa-business-pack/work/recipes/qemu-rx-hakoniwa/build/hakoniwa-qemu
(cd "$BUILD_DIR/linetrace-source/guests/rx-linetrace" && \
  CARGO_HOME="$BUILD_DIR/cargo-home" RUSTC="$RX_TOOLCHAIN/bin/rustc" \
  "$RX_TOOLCHAIN/bin/cargo" fetch --locked --target rx-none-elf)
```

そのあと、ビルドとインストールをします。

```bash
python3.12 tools/workspace.py run -- python tools/recipe.py build --recipe "$recipe"
python3.12 tools/workspace.py run -- python tools/recipe.py install --recipe "$recipe"
```

- どちらも、最後にすべての行が `[SATISFIED]` になれば成功です。
- この警告は出てよい：`build` のログには、`warning` を含む行が 96 行ほど出ます。すべて、hakoniwa-mujoco-robots が取り込んでいる `thirdparty/hakoniwa-pdu-endpoint` のソースから出るものです（`-Wunused-parameter`、`-Wunused-variable`、`-Wunused-function`、`-Wreorder`）。それ以外のソースからは出ません。

### 2.5 プラントの決定性を確かめる

```bash
work/foundation/install/python/bin/python ../hakoniwa-qemu/tools/hako.py smoke determinism \
  --config work/recipes/qemu-rx-hakoniwa/build/hakoniwa-qemu/qemu-rx-hakoniwa.json \
  --build-dir work/recipes/qemu-rx-hakoniwa/build/hakoniwa-qemu \
  --install-dir work/recipes/qemu-rx-hakoniwa/install
```

「`PASS: 5 runs identical and equal to the model (52 lines)`」と出れば成功です。プラントを 5 回動かし、5 回の結果が同じで、しかも参照モデルと一致することを確かめています。30 秒ほどかかります。

決定性を確かめるのは、この手順です。2.6 のライントレースは決定性を確かめるものではありません。

### 2.6 ライントレースを動かす

画面を出さずに（ヘッドレスで）動かします。

```bash
HAKO_TB3_DISABLE_VIEWER=1 python3.12 tools/workspace.py run -- python tools/recipe.py launch --recipe "$recipe"
```

- TurtleBot3 は、楕円のコースを 1 周するのに、シミュレーション時間で 60 秒ほどかかります。実時間でも、ほぼ同じです。
- 1 周したら、Ctrl+C を押します。「`state -> TERMINATED`」が出て、QEMU、ブリッジ、MuJoCo、ペーサーのプロセスがすべて終わります。
- そのすぐあとに、`workspace.py` の `KeyboardInterrupt` のトレースバックが出ます。これは Ctrl+C を受けた `workspace.py run` が出すもので、その前に「`state -> TERMINATED`」が出ていれば正常に終わっています。
- 1 周したかどうかは、次のコマンドで確かめます。

```bash
python3.12 tools/workspace.py run -- python recipes/config/qemu-rx-runtime.py verify --latest
```

「`PASS: full lap in 58.10 simulated seconds. CMT0 mode=10; guest steps=5820.`」のように出れば成功です。

- 周回時間と `guest steps` は、回ごとに少しずつ違います。4 回動かしたときは、58.1〜59.2 秒、5820〜5930 steps でした。ライントレースは、実時間のペーサーで QEMU と歩調を合わせて動いているからです。不具合ではありません。
- 1 回分のログは、`work/recipes/qemu-rx-hakoniwa/runs/run-<ID>/` に残ります。
  - `pacer.log`：実時間との比（`rtf`）と、ペーサーが待っていた割合（`idle`）。WSL2 では、ずっと `rtf=1.000 idle=100%` でした。CPU に十分な余裕があるということです。
  - `bridge.log`：TurtleBot3 の位置と、ゲストのステップ数。
- この警告は出てよい：各プロセスの `.err` に「`Warning: Log message truncated to fit 256 byte limit.`」が、1 回につき合わせて 9 行出ます（bridge 3 行、pacer 2 行、qemu 2 行、tb3 2 行）。箱庭のコアのログは 1 行 256 バイトまでなので、それより長い行が切られたという知らせです。動作には影響しません。
- `qemu.err` の「`qemu-system-rx: terminating on signal 15`」は、Ctrl+C のあとで launcher が QEMU を止めたときに出るものです。

## 3. 測った結果

### 3.1 待ちの休みで、CPU 使用率が 302 % から 11 % に下がった

**測ったこと**：ライントレースをビューアなしで動かし、40 秒間のプロセスごとの CPU 使用率を、
CPU 時間の増え方から出しました。Core の版と、待ちの休み（`HAKO_ASSET_IDLE_SLEEP_USEC`）だけを変えています。

![ライントレース中のプロセスごとの CPU 使用率。直す前は QEMU、ブリッジ、TB3 がそれぞれ約 100 %、直した後はそれぞれ約 4 %](assets/qemu-rx-cpu-before-after-ja.png)

| | 直す前（Core 722ce022） | 直した後（Core 2cedb9e6、休み 200 µs） | 比較用（直した後の Core、休み 0） |
| --- | --- | --- | --- |
| QEMU | 99.7〜100.1 % | 3.2〜3.7 % | 100.0〜100.1 % |
| ブリッジ | 102.0〜102.3 % | 3.8〜3.9 % | 102.3 % |
| TurtleBot3 | 99.5〜99.8 % | 3.5〜3.9 % | 99.7〜99.8 % |
| ペーサー | 0.3〜0.4 % | 0.3〜0.5 % | 0.3〜0.4 % |
| 合計 | 302〜303 % | 10.8〜12.1 % | 302〜303 % |
| 実時間比 | 1.000 | 1.000 | 1.000 |
| 楕円の 1 周 | 測っていない | 3 回とも成功（53.9〜54.4 秒） | 3 回とも成功（55.0〜55.8 秒） |

（2026-12-13、Apple シリコンの Mac、各 3 回）

**分かったこと**：

- 直す前は、QEMU、ブリッジ、TurtleBot3 が、それぞれ CPU を 1 つずつ使い切っていました。
  ペーサーは時間の 100 % を待っていたので、処理が重かったのではありません。
  世界時刻を待つあいだ、休まずに聞き直し続けていただけです。
- Core に入った待ちの休み（hakoniwa-core-pro #121）を使うと、どれも 4 % 前後に下がりました。
  実時間比も、楕円の 1 周も変わりません。
- 同じ新しい Core でも休みを 0 にすると、302 % に戻ります。下がった分は、休みの効果です。
- 1 周の時間が 1 秒ほど違うのは、実時間で動かしているためです。実時間で動かすと、TurtleBot3 の軌跡は毎回少しずつ変わります。

**使い分け**：休みは、実時間に合わせて動かすときだけ使います。全速で回す決定性テストでは使いません。
設定しなければ、今までどおり休まずに聞き直します。

### 3.2 プラントの決定性

同じプラントのテストを 5 回動かし、5 本の記録を比べます。5 本は、共通の長さの範囲で 1 バイトも違わず、
参照モデルの値とも一致しました（Mac と WSL2 で確認）。

## 4. 限界

- **シミュレーションだけです**。実機の RX につなぐ仕組みは含みません。
- **RX62N のマシンの上で動かしています**。ゲストの CPU は選べます（RXv1〜RXv3e）。ただし、周辺の機能は QEMU が持っている分だけです。
- **入出力は 1 つずつ、それぞれ 256 バイトまで**です。センサーやアクチュエータが増えると、PDU の割り当てを考え直す必要があります。
- **1 回の実行につき、共有メモリの領域を 1 つ使います**。Recipe は、起動ごとに新しい領域を作ります。
- **QEMU のスナップショットや移動（migration）は使えません**。
- **遅い PC では、実時間に追いつかないことがあります**。実時間比が 1 を下回り、ペーサーの待ちが 0 % に近いときは、その PC の処理が足りていません。

## 5. 使っている部品と版

版の正本は Recipe です。

| 部品 | 置き場所 | 役目 | ライセンス |
| --- | --- | --- | --- |
| CDEF-inc/qemu | `../cdef-qemu` | hakoniwa-asset デバイス入りの QEMU 11.1.2 | QEMU のライセンス（主に GPL-2.0） |
| hakoniwa-qemu（hakoniwalab/hakoniwa-qemu、CDEF-inc/hakoniwa-qemu の fork） | `../hakoniwa-qemu` | ゲスト、プラント、ブリッジ、`tools/hako.py` | MIT |
| CDEF-inc/rx-rust | `../rx-rust` | RX の Rust の実行時ライブラリ（`rx-rt`） | MIT または Apache-2.0 |
| hakoniwa-core-pro | `../hakoniwa-core-pro` | 箱庭 Core | MIT |
| hakoniwa-mujoco-robots | `../hakoniwa-mujoco-robots` | MuJoCo の TurtleBot3 | MIT |
| hakoniwa-pdu-python | `../hakoniwa-pdu-python` | Launcher | MIT |
| hakoniwa-urban-mobility | `../hakoniwa-urban-mobility` | 実時間のペーサー | MIT |
