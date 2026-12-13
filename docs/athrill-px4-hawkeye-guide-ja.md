# Athrill 上の PX4 で x500 を飛ばし、Hawkeye で見る

この [Recipe](../recipes/examples/athrill-pixhawk-px4-hakoniwa-x500-hawkeye.yaml) で、Pixhawk 4 用の PX4 を Athrill 上で起動し、箱庭ドローン x500 の離陸、ホバリング、着陸を Hawkeye で観察できます。PX4 と x500 の物理演算は一つの Athrill プロセスで動きます。Hawkeye には同じ PC の UDP 19410、任意で開く QGroundControl（QGC）には UDP 14550 に MAVLink が届きます。

## 準備

- Apple silicon Mac または Linux x86_64（手順は Ubuntu 24.04 向け）で、Git、Python 3.12 以上、Ruby 3.x、CMake、C/C++ コンパイラを用意します。初回はソースとリリースファイルを取得するためネット接続が必要です。仮想 SD カードとビルド成果物を置ける空き容量を確保してください。仮想 SD カードだけで約 1 GiB 使います。
  `python3 --version` と `ruby --version` でバージョンを確認してください。 [Business Pack の入門手順](getting-started-ja.md)
- Hawkeye Desktop v0.5.0 以降を同じ PC にインストールします。Recipe のビルド対象はシミュレーション側です。 [Hawkeye のインストール手順](https://px4.github.io/Hawkeye/installation)
- 箱庭ドローン v5.2.0 の公開バイナリを使います。実行前に利用目的が非商用ライセンスの範囲に入ることを確認してください。 [箱庭ドローンのライセンス（日本語）](https://github.com/toppers/hakoniwa-drone-core/blob/v5.2.0/LICENSE-ja.md)

macOS では Xcode Command Line Tools を用意し、次を実行します。

```bash
brew install cmake libyaml pkg-config glfw
```

Ubuntu では次を実行します。

```bash
sudo apt-get install build-essential cmake libyaml-dev pkg-config
```

## Recipe の実行

1. Business Pack リポジトリのルートで操作ガイドを生成し、Workspace に入ります。

   ```bash
   python3 tools/recipe.py guide --recipe recipes/examples/athrill-pixhawk-px4-hakoniwa-x500-hawkeye.yaml
   python3 tools/workspace.py enter
   ```

2. `(hako)` プロンプトが出たら、ソースの固定リビジョンと取得先を確認し、環境を構成します。`configure` は既定で Business Pack と同じ階層にある `hawkeye-` で始まる専用ディレクトリにソースを揃えます。

   ```bash
   python tools/recipe.py plan --recipe recipes/examples/athrill-pixhawk-px4-hakoniwa-x500-hawkeye.yaml
   python tools/recipe.py configure --recipe recipes/examples/athrill-pixhawk-px4-hakoniwa-x500-hawkeye.yaml
   ```

3. `build` で PX4 ELF と箱庭ドローンの OS 別 ZIP を取得して SHA-256 を確認し、Athrill、箱庭 Core PRO SDK、インプロセス用センサーデバイスをビルドします。`install` で実行に必要なファイルを Recipe の作業ディレクトリに配置します。

   ```bash
   python tools/recipe/athrill_px4_hawkeye.py build
   python tools/recipe/athrill_px4_hawkeye.py install
   ```

4. Hawkeye を起動して **Connect to a vehicle** を選び、UDP 19410 で待ち受けます。QGC も使う場合は、同じ PC で起動して UDP 14550 で待ち受けます。その後、`(hako)` シェルでシミュレーションを起動します。

   ```bash
   python tools/recipe/athrill_px4_hawkeye.py launch
   ```

   初回は `run.py` が仮想 SD カードと F-RAM を作成し、x500 用の PX4 パラメーターを保存します。数分かかることがあります。`nsh>` が表示されるまで待ちます。ファイルの配置先は `work/recipes/athrill-pixhawk-px4-hakoniwa-x500-hawkeye/install/examples/px4-hakoniwa/` です。

## 飛ばす

起動に使ったターミナルの `nsh>` に次を入力します。

```text
commander takeoff
```

`Arming denied` や `Takeoff denied` が出たら、推定器が安定するまで数秒待ってから同じコマンドを入力します。Hawkeye で上昇とホバリングを確認したら、同じコンソールで着陸させます。

```text
commander land
```

起動時に離陸を自動で要求する場合は、`launch` の代わりに以下を実行します。 `run.py` が PX4 コンソールに離陸を要求し、拒否された場合は再試行します。

```bash
python tools/recipe/athrill_px4_hawkeye.py launch --takeoff
```

着陸後はシミュレーションのターミナルで **Ctrl+C** を押します。`(hako)` に戻ってから `exit` で Workspace を抜けます。

## 見えるもの

- Hawkeye で機体の位置、高度、姿勢、飛行軌跡を確認できます。
- 地上で機体が静止していても、`x500-gps` の模擬 GPS ドリフトで水平の軌跡が 1 m 程度ふらつくことがあります。
- 離陸直後に PX4 がホームの基準高度を更新すると、ホームに対する表示高度が 1 m 程度段差状に変わることがあります。更新を確認するには、離陸前後に PX4 コンソールで `listener home_position` を実行して `alt` を見比べます。`run.py` は推定器の高度基準に気圧計を使うよう `EKF2_HGT_REF=0` を設定します。

## 制限

- macOS では、箱庭ドローン v5.2.0 の公開 `mac.zip` に含まれるライブラリを動かすために **macOS 27.2 以降**が必要です。
  <!-- TODO: 箱庭ドローンの公開 mac ライブラリがより古い macOS を対象に再ビルドされたら最低バージョンを見直す。 -->
- Windows x64 は未検証です。ネイティブビルドには Visual Studio 2022 の C++ ワークロードと vcpkg（`VCPKG_ROOT`）、athrill-device の [PR #195](https://github.com/hakoniwalab/athrill-device/pull/195)（`feat/inproc-windows`、`9bbebaf6e27f142f8ba5c9e1b10677bf2317810a`）、および `hako_service_c.lib` を含む再公開版の箱庭ドローン v5.2.0 `win.zip` が必要です。
- この手順で観察するのはソフトウェア上の飛行です。Recipe のビルドから着陸までの OS 別検証結果は、Recipe YAML の `validation` に記録します。

## 構成とライセンス

Athrill STM32 は JIT と tick skip を有効にしてビルドします。PX4 v1.17.0 の公開 Pixhawk 4 ELF が模擬センサーを読み、モーター出力を返すと、インプロセス用センサーデバイスが x500 の物理演算を進めます。箱庭 Core PRO SDK はソースからビルドし、物理演算には箱庭ドローン v5.2.0 の公開バイナリを使います。Hawkeye は PX4 の MAVLink を受信して表示します。

- 箱庭ドローン v5.2.0 の公開バイナリは非商用ライセンスです。 [箱庭ドローンのバイナリ利用条件](https://github.com/toppers/hakoniwa-drone-core/blob/v5.2.0/LICENSE-ja.md)
- PX4 は BSD 3-Clause です。 [PX4 のライセンス](https://github.com/PX4/PX4-Autopilot/blob/v1.17.0/LICENSE)
- Athrill STM32 のターゲットとランチャーは MIT、Athrill コアは TOPPERS ライセンスです。 [Athrill STM32 のライセンス](https://github.com/hakoniwalab/athrill-target-stm32/blob/v1.0.0/LICENSE) · [TOPPERS ライセンス](https://www.toppers.jp/license.html)
