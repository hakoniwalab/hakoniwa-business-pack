# Hakoniwa Workspace Environment

[English](hakoniwa-workspace-environment.md)

## 目的

Hakoniwa Foundationは、共通バイナリ、ライブラリ、Python venv、Core設定、runtime状態を`work/foundation/`へ集約します。

Hakoniwa Workspace Environmentは、そのFoundationを選択した**子プロセスだけ**へ適用する実行環境です。ユーザーの親シェルやsystem Pythonを書き換えず、古い`hakopy.pyd`、永続的な`PYTHONPATH`、別venvなどが現在のFoundationより先に選択されることを防ぎます。

## 標準ユーザー操作

OSに関係なく、入口は次の1コマンドです。

```bash
python tools/workspace.py enter
```

`enter`は内部で必要な準備を更新してから、隔離された子シェルを起動します。

- activation scriptを再生成する
- Foundation venvがある場合はPython bootstrap `.pth`を更新する
- 最新のWorkspace環境変数を構築する
- ユーザーprofileを読み込まない子シェルを起動する
- プロンプト先頭へ`(hako)`を表示する

例:

```text
(hako) tmori@TakashinoMBP hakoniwa-business-pack %
```

この表示がある間だけHakoniwa Workspace Environment内です。

子シェルの開始ディレクトリは、`tools/` がある `hakoniwa-business-pack` の
checkoutルートです。`HAKONIWA_WORK_DIR`で成果物の保存先を変更していても、
開始ディレクトリは変わりません。`enter`と子シェル内の操作は別々に実行してください。

作業を終了するときは、OSに関係なく次を実行します。

```bash
exit
```

子シェルが終了し、親シェルへ戻ります。親シェルの環境変数は変更されていないため、個別の復元操作は不要です。

`exit`はcheckoutやFoundation・Recipeのビルド成果物を削除しません。
再開時は同じcheckoutとwork directoryを選んで再び`enter`します。
実行中のRecipeは先にそのRecipeの停止手順で終了してください。
ROS 2など別のPython環境が必要な操作は、その手順で指定された別ターミナルで行い、
Foundation venvと混ぜないでください。

標準運用は次の対です。

```text
enter -> Hakoniwa作業 -> exit
```

## 管理対象

標準workspaceは次です。

```text
work/foundation/
├── install/
│   ├── bin/
│   ├── lib/
│   ├── python/                  # Foundation共通venv
│   └── share/hakoniwa/python/  # Core hakopy
├── config/cpp_core_config.json
├── activate
└── Activate.ps1
```

Workspace Environmentは次を設定します。

- `HAKONIWA_WORKSPACE_ACTIVE=1`
- `HAKONIWA_WORKSPACE_ROOT=<business-pack-root>`
- `HAKONIWA_HOME=<workspace>/work/foundation/install`
- `HAKO_CONFIG_PATH=<workspace>/work/foundation/config/cpp_core_config.json`
- `HAKO_PDU_ENDPOINT_RUNTIME_DIRS=<workspace>/work/foundation/install/bin`
- `VIRTUAL_ENV=<workspace>/work/foundation/install/python`
- `PYTHONNOUSERSITE=1`
- Foundation Python、binary、library path

`PYTHONPATH`と`PYTHONHOME`は引き継ぎません。

## 1コマンドだけ実行する

CI、Recipe wrapper、AI agentなどの非対話実行では、次を使います。

```bash
python tools/workspace.py run -- <command> [args...]
```

`run`も内部で`prepare`相当を実行してから、同じWorkspace環境でコマンドを起動します。

例:

```bash
python tools/workspace.py run -- python tools/foundation.py doctor \
  --recipe recipes/examples/drone-single-mujoco-threejs.yaml
```

別のディレクトリを基準にしたコマンドをOS固有のshellに依存せず実行するには、そのディレクトリを明示します。

```bash
python tools/workspace.py run --cwd ../component-repository -- python assets/check.py
```

コマンド自身が明示的な相対パスの場合、`run` は実行前に `--cwd` を基準とした絶対パスへ解決します。
`python` のような裸の名前は、従来どおり `PATH` から検索します。

```bash
python tools/workspace.py run --cwd ../component-repository -- ./bin/check
```

## Python bindingの検証

Workspaceへ入った後、次で実際に選択されたPythonとmodule originを確認できます。

```bash
python tools/workspace.py doctor
```

次を検証します。

- `sys.executable`がFoundation venv配下である
- `sys.prefix`がFoundation venv配下である
- `hakopy`、`hakoniwa_pdu`、`hakoniwa_pdu_endpoint`がFoundation workspace配下から解決される

Business Pack FoundationのPython契約はCPython 3.12 以上（推奨 3.14）です。
`tools/foundation.py`はcomponentのbuild/install前にこのidentityを検証し、Coreには
CPython 3.12を下限とするabi3版`hakopy`を要求します。Foundation `doctor`はこのartifactを
CPython 3.12以降で受け入れます。明示的な`soabi` Receiptだけは現在のinterpreterと
SOABIが完全一致する必要があります。互換性metadataがない場合やABIが一致しない場合は
`INCOMPATIBLE`とし、未宣言のextensionへ暗黙fallbackしません。

## 互換用の低レベル操作

`prepare`、POSIXの`activate`、PowerShellの`Activate.ps1`は互換性とデバッグのために残します。ただし、通常ユーザー向けの標準操作ではありません。

```bash
python tools/workspace.py prepare
source work/foundation/activate
deactivate_hakoniwa
```

```powershell
. .\work\foundation\Activate.ps1
Exit-HakoniwaWorkspace
```

新しい運用では、OS差をユーザーへ露出しない`enter`と`exit`を使用してください。

## Workspace identityのbest-effort診断

現在のshellがこのrepository用のmanaged Workspaceかどうかは、次で明示的に確認できます。

```bash
python tools/workspace_guard.py
```

このcheckは、Workspace marker、root、Foundation path、Python隔離用の環境変数を確認し、
不一致ならnon-zeroで終了します。一方、`recipe.py`の`doctor`、`plan`、`configure`、
`launch`と、`foundation.py`の`toolchain`、`doctor`、`plan`、`build`への組み込みは
advisoryです。不一致を`WARNING`として表示しますが、bootstrapや復旧を妨げないよう
command自体は続行します。

このguardは完全な強制境界やsecurity機構ではありません。個別Recipe toolを直接実行
した場合など、迂回できる経路があります。またclean bootstrapを許すため、Foundation
Pythonやinstall artifactが既に存在することは要求しません。警告を受けた場合は、
repository rootで次のいずれかを使用して再実行します。

```bash
python tools/workspace.py enter
python tools/workspace.py run -- <command>
```

## コアの更新と共有メモリの置き場所

箱庭コアは、共有メモリと master の鍵を `work/foundation/runtime/mmap` のファイルに置きます。持ち主が死んだ鍵を検出するコア（hakoniwa-core-cpp#62、hako-cmd 1.1.0 以降）は、古いコアが残したファイル（4096 バイトの `flock.bin`）があると、master の起動を止めます。同じ置き場所で新旧のコアを混ぜて使うことはできません。

この置き場所は Foundation だけのもので、Foundation はコアの部品をまとめて入れ直すので、更新の仕上げは Workspace の入り口（`enter` / `run`）で行います。

- 置き場所には、それを作ったコアの印（`.hakoniwa-runtime.json`：hako-cmd の版と共有メモリの形式の版）があります。入れ直したコアと印が違う（印がなく古い `flock.bin` がある）とき、この Workspace の Launcher が動いていなければ、古いファイルを `work/foundation/runtime/mmap-upgrade-<日時>/` に移し（証拠として新しい 3 つまで残す）、印を書き直します
- Launcher が動いているときは何も移さず、止めてから入り直すよう表示します
- 走行中に持ち主が死んだ鍵（`hako-cmd check` が ABORT）の片付けは、これとは別に、止めてから `hako-cmd recover` で行います

## 責務境界

| レイヤ | 責務 |
| --- | --- |
| Component `hako.py install` | Python/native artifactをFoundation install境界へ配置する |
| Foundation workspace | 共通venv、Core Python、config、runtime、Receiptを所有する |
| Workspace Environment | ambient Python/path状態を遮断し、Foundationを子プロセス環境の先頭へ置く |
| `doctor` / smoke | 実際に解決されたPython/module originを確認する |
| Recipe / Launcher wrapper | `workspace.py run`または同じ環境契約でプロセスを起動する |

必要なのはOSごとのactivation手順ではなく、選択したHakoniwa Foundationへ入って、作業後にその子シェルを終了する明確な運用です。

## Recipe 境界を迂回しない

Foundation の `doctor`、`plan`、`build` が、選択した Recipe の
`foundation_requirements` 欠落や不正を報告した場合、その結果は Recipe の妥当性を
示す停止条件です。兄弟 Component repository の `tools/hako.py`、doctor、build、
install を直接実行して処理を続けてはいけません。

Component repository は Recipe と Foundation が利用する source input です。
Component-local な `.hako`、venv、build、install は、Recipe がその path の所有を
明示していない限り、Foundation の状態や検証証跡にはなりません。

管理対象の実行可能 Recipe は、次を宣言します。

```yaml
execution_environment:
  workspace:
    mode: managed

foundation_requirements:
  component-id:
    capabilities:
      required_capability: true
```

Foundation Component を使わず Foundation Python だけを使う管理 Recipe は、同じ境界を
空の Component 集合として明示します。

```yaml
foundation_contract:
  mode: required
  reason: This Recipe uses Foundation Python for its Python-only workflow.

execution_environment:
  workspace:
    mode: managed
  hakoniwa:
    install_prefix: work/foundation/install

foundation_requirements: {}

runtime_dependencies:
  python:
    interpreter: work/foundation/install/python
    requirements: recipes/requirements/<recipe-id>.txt
```

これは Foundation の迂回ではありません。`doctor` は Foundation Python を確認し、
`configure` はその runtime を初期化または検証してから Recipe 固有の requirements を
導入します。Component の build は行いません。2 つの Python 宣言が揃わない空の
`foundation_requirements` は引き続き不正です。

該当する宣言が揃ってから、`enter -> Foundation -> Recipe operations -> stop -> exit`
の順に進みます。生成物と実行状態の正は Business Pack の `work/` 配下です。
