# QEMU RX と箱庭の連成シミュレーション ガイド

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
