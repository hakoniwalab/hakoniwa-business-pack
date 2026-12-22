# MuJoCo に依存するリポジトリと、版の上げ方

MuJoCo の版を上げるときに、どのリポジトリを、どの順番で直し、何を確かめるかをまとめます。
MuJoCo 3.16.0 から 4.2.0 への移行（2026-12-23）で実際に行った内容が元になっています。

- [依存ツリー](#依存ツリー)
- [版が書かれている場所](#版が書かれている場所)
- [更新の順番](#更新の順番)
- [テストと合格の条件](#テストと合格の条件)
- [つまずいた所](#つまずいた所)

## 依存ツリー

枝の下にあるものが、上にあるものの版に合わせて動きます。`［非公開］` は契約者向け、または社内のリポジトリです。名前だけを書き、リンクは付けません。

```text
MuJoCo 公式リリース（本体）と PyPI（mujoco-core）
│
├─ hakoniwa-business-pack …… 配布ファイルと SHA-256 の一覧。Workspace に 1 版につき 1 つだけ置く
│   │
│   ├─ hakoniwa-mujoco-robots …… 車とアームの C++ プログラムの版の基準
│   │   ├─ hakoniwa-urban-mobility（車）…… 車のプログラムをこの版で作る
│   │   └─ hakoniwa-robot-arm …… NOVA5 は版が違うとモデル作成が止まる
│   ├─ hakoniwa-environment-studio …… World の生成と検査（Python）
│   │   ├─ hakoniwa-urban-mobility（World）
│   │   └─ hakoniwa-scenario-pro［非公開］
│   ├─ hakoniwa-robot-runtime …… ros2_control の Docker イメージ
│   └─ hakoniwa-mujoco-sensors-pro［非公開］
│       └─ hakoniwa-sensor-pro …… バイナリのリリースで配布
│
├─ hakoniwa-camera-pro［非公開］…… 描画の部品（libmujoco_filament）も使う。
│                                     今は自分でダウンロードする（Workspace の共通の置き場は未使用）
│
├─ hakoniwa-drone-pro［非公開］
│   └─ hakoniwa-drone-core …… MuJoCo を同梱したバイナリのリリースで配布
│       ├─ hakoniwa-urban-mobility（ドローン）
│       ├─ hakoniwa-drone-show
│       └─ athrill-device → athrill-target-stm32 …… 同梱された MuJoCo を使う
│
└─ 自分の環境だけで使うもの
    ├─ hakoniwa-mbody-registry …… tools/ackermann だけ
    ├─ hakoniwa-fpv-drone …… 任意の showroom だけ
    └─ hakoniwa-envsim …… MUJOCO_ROOT を渡したときのテストだけ
```

**ドローンの系統は、あとから別に上げます。** Drone Core は自分の MuJoCo を同梱して配るので、新しいリリースが必要だからです。
Urban のドローンのモデルも、同梱された MuJoCo で作られます。
車の側だけ 4.2.0 に上げた状態（Drone Core は 3.16.0）で、Urban のドローンが動くことは**まだ確かめていません**（2026-12-23）。

## 版が書かれている場所

基準は、各リポジトリの `MUJOCO_VERSION.txt` です。ほかの場所は、これに合わせて直します。

| リポジトリ | 直す場所 | 書き漏れを見つけるテスト |
|---|---|---|
| hakoniwa-business-pack | `catalog/mujoco-releases.json`（ファイル名と SHA-256）、`catalog/components/` の説明文とライブラリ名 | なし |
| hakoniwa-mujoco-robots | `MUJOCO_VERSION.txt` | なし（ビルドがこのファイルを読む） |
| hakoniwa-environment-studio | `MUJOCO_VERSION.txt`、`recipes/requirements/` | `tests/test_mujoco_version.py` |
| hakoniwa-robot-runtime | `MUJOCO_VERSION.txt`、`ros2/docker/Dockerfile.jazzy*` | `tests/test_mujoco_version.py` |
| hakoniwa-urban-mobility | `MUJOCO_VERSION.txt`、`recipes/requirements/`、Recipe の版の表記 | `tests/test_mujoco_version.py` |
| hakoniwa-scenario-pro | `MUJOCO_VERSION.txt`、`requirements.txt`、`recipes/`、文書 | `tests/test_mujoco_version.py`（文書は対象外） |
| hakoniwa-mujoco-sensors-pro | `MUJOCO_VERSION.txt`、`src/mujoco/mujoco_ray_arithmetic.hpp` の対応版 | 光線のテスト |
| hakoniwa-robot-arm | `recipes/nova5/model-forge-requirements.txt`、`recipes/excavator/` の 2 ファイル、README | 掘削機のテスト（掘削機だけ） |
| hakoniwa-camera-pro | `sensors/mujoco_filament/VERSION`（版とコミット） | なし |
| hakoniwa-sensor-pro | 手で直さない。hakoniwa-mujoco-sensors-pro から写し、リリースを作り直す | リリースのテスト |
| hakoniwa-drone-pro、hakoniwa-drone-core | `MUJOCO_VERSION.txt`、`NATIVE_RUNTIME_REQUIREMENTS.yaml` のライブラリ名、同梱する MuJoCo | リリースのテスト |
| athrill-device | `board/common/CMakeLists.txt` のライブラリ名（版が直接書かれている） | なし |
| athrill-target-stm32 | `versions.txt` の `hakoniwa-drone-core` | リリースの手順 |
| hakoniwa-mbody-registry | `tools/ackermann/requirements.txt` | なし |
| hakoniwa-fpv-drone | `pyproject.toml` の `showroom`（`mujoco>=3.3,<4`） | なし |

新しいリポジトリが増えると、この表は古くなります。版を上げる前に、Workspace の親フォルダで次を実行し、
表にない場所がないかを見ます。チェックアウトしていないリポジトリは調べられません。
過去の検証を記録した Recipe の古い版は、そのままで構いません。

```bash
for r in */; do git -C "$r" grep -nIE 'mujoco(-core)?(\[[a-z]+\])? *(==|>=|<)|libmujoco\.(so\.)?[0-9]' -- '*.txt' '*.toml' '*.yaml' '*.yml' '*.cmake' '*Dockerfile*' 2>/dev/null | sed "s|^|$r|"; done
```

## 更新の順番

全部のリポジトリに同じ名前の作業ブランチを作り、**そろえて確かめてから、上から順に続けてマージします。**
途中で止めると、版の違うリポジトリが main に混ざります。NOVA5 のモデル作成は、版が違うと止まります。

1. **公式の配布を確かめる。** 使う OS のファイルと、同じ版の `mujoco-core` が PyPI にあること。
   変更点では、パッケージの分割、ファイル名、対応 OS、光線と接触の計算を見ます。
2. **hakoniwa-business-pack。** 一覧に新しい版を足します。古い版は消しません（ドローンなどが使います）。
   ここにない版は、ほかのリポジトリの configure でダウンロードできません。
3. **hakoniwa-mujoco-robots。** 車とアームの基準です。
4. **hakoniwa-environment-studio、hakoniwa-robot-runtime、hakoniwa-mujoco-sensors-pro、hakoniwa-camera-pro。**
   互いに待たずに進められます。
5. **hakoniwa-scenario-pro、hakoniwa-urban-mobility（車と World）。**
6. **hakoniwa-robot-arm。** 必ず hakoniwa-mujoco-robots のあとにマージします。
   teras-project の Robot Arm には、別に Pull Request が必要です。
7. **リリースで配るもの。** main へのマージとは別の作業です。
   - hakoniwa-mujoco-sensors-pro → hakoniwa-sensor-pro のリリース
   - hakoniwa-drone-pro → hakoniwa-drone-core のリリース → Urban のドローン、hakoniwa-drone-show、
     athrill-device、athrill-target-stm32

## テストと合格の条件

**先に main で同じテストを流し、結果を取っておきます。** 前からある不合格と、今回の不合格を分けるためです。
合格は「main にない不合格が 0 件」です。

### 1. リポジトリごと

| リポジトリ | 流すもの | 合格の条件 |
|---|---|---|
| hakoniwa-business-pack | `python -m unittest discover -s tools/tests -p "test_*.py"` | 全部合格 |
| hakoniwa-mujoco-robots | `python tools/hako.py build`（引数は `.github/workflows/` のとおり） | ビルドでき、プログラムが新しい版の libmujoco を使う |
| hakoniwa-environment-studio、hakoniwa-urban-mobility、hakoniwa-scenario-pro | `tests/` の全部 | main にない不合格が 0 件 |
| hakoniwa-mujoco-sensors-pro | `ctest`。macOS arm64、Linux arm64、Linux x64、Windows x64 | 全部合格 |
| hakoniwa-robot-runtime | `ros2/docker/Dockerfile.jazzy` と `Dockerfile.jazzy-asset` のビルド | 両方の中で `import mujoco` でき、版が合う |
| hakoniwa-robot-arm | `tools/tests`、全機種のモデル作成、2 機種以上のビルドと起動 | 新旧の版で 2 秒動かし、関節の値がほぼ同じ（4.2.0 では差が 3e-13 以下。土の粒を入れた掘削機は除く） |

### 2. 新しい Workspace で、お客さんと同じ手順

**ここがいちばん大事です。** 開発機には必要なものが全部入っているので、手順や依存の書き漏れが見えません。
新しいフォルダに clone し、`HOME` と `PATH` を最小にした端末で、文書に書かれた手順だけを使います。
macOS、Linux（または WSL2）、Windows で行います。

Foundation と Recipe の準備は [Urban のクイックスタート](https://github.com/hakoniwalab/hakoniwa-urban-mobility/blob/main/docs/quickstart-ja.md)のとおりに行い、
`plain-hakoniwa-cart-ride` を 75 秒走らせます。

| 見るもの | 合格の条件 |
|---|---|
| 設定、起動、停止 | すべて終了コード 0。手で何も足していない |
| 使っている MuJoCo | Python は `mujoco-core` だけで、新しい版。車のプログラムも新しい版の libmujoco を使う |
| 停車（`logs/control-hakoniwa-cart-api.out` の `convoy stop`） | `station` と `destination` の両方 |
| 乗客（`logs/people-rides.jsonl`） | `ride` が 3、`alight` が 3 |
| 速さ（pacer のログの `rtf`） | 1.000 |

ログの場所は `work/recipes/urban-car-rc/` です。3 回続けて走らせます。**起動したことだけで合格にしないでください。**

### 3. 今ある Workspace の更新

古い版で作った Workspace を main に更新し、設定のコマンドを 2 つ流してから、同じ走行を 1 回行います。
手で消したり入れ直したりせずに、新しい版へ切り替わることが条件です。

```bash
python tools/recipe.py configure --recipe ../hakoniwa-urban-mobility/recipes/usecases/urban-car-rc.yaml
```

```bash
python tools/workspace.py run -- python ../hakoniwa-urban-mobility/tools/urban_simulation.py configure --composition ../hakoniwa-urban-mobility/recipes/compositions/plain-hakoniwa-cart-ride.yaml
```

### 4. マージのあと

各リポジトリの main が、確かめた内容と同じことを確認します。

## つまずいた所

3.16.0 から 4.2.0 への移行で起きたことです。

- **Python のパッケージが分かれた。** 4.x で必要なのは `mujoco-core` だけです。`mujoco` 3.x と同じフォルダに書くので、
  上書きで入れると import できなくなります。`recipe.py configure` は、古い方を先に外します。
- **macOS のファイル名が変わった。** `macos-universal2` から `macos-arm64` になり、Intel Mac 用はありません。
- **光線の計算の順番が変わった。** Sensor PRO の高速な探索は、MuJoCo と最後の桁まで同じになるように作ってあります。
  対応を確かめていない版と CPU の組み合わせでは、自動的に MuJoCo の計算に切り替わり、結果は正しいまま遅くなります。
  4.2.0 では macOS arm64 だけ対応済みです。テストの期待も、組み合わせごとに変える必要があります。
- **Sensor PRO の描画テストは、並列に流すとたまに落ちる。** テスト同士が同じ一時ファイルを使うためで、版とは関係ありません。
  `ctest -R Render -j1` で流し直して判断します。
- **テスト用の作業フォルダが空だと、Urban の不合格が増える。** main と比べるときは、`HAKONIWA_WORK_DIR` も同じにします。
- **macOS の CI が始まらないことがある。** GitHub の実行機が足りないときです。同じ内容を手元で流して判断します。
- **テストが Windows だけで落ちることがある。** `/` で始まるパスは、Windows では絶対パスとして扱われません。
