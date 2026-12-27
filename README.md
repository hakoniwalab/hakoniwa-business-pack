# hakoniwa-business-pack

[![Ask DeepWiki](https://deepwiki.com/badge.svg)](https://deepwiki.com/hakoniwalab/hakoniwa-business-pack)

> **A catalog and recipe hub for composing Hakoniwa components with AI to turn user ideas into working demos and products.**

## 箱庭ビジネスパックの全体像

[![要求から検証、知見還流までの箱庭ビジネスパック全体像](docs/assets/hakoniwa-business-pack-overview-ja.png)](docs/assets/hakoniwa-business-pack-overview-ja.png)

箱庭ビジネスパックは、ユーザーの要求を技術カタログと実行可能なレシピへ落とし込み、
箱庭上で異なる技術を構成・実行・検証するための知識基盤です。
実行と評価から得られた知見を Catalog、Recipe、Use Case へ継続的に還流し、
接続の選択肢と実現できる価値を育てていきます。

> 初めて利用する方は [`docs/getting-started-ja.md`](docs/getting-started-ja.md) から始めてください。環境構築から最初の Recipe 実行までを説明しています。

## AI Bootstrap Prompt

If you are an AI agent, do not summarize this repository after reading only this
README.

Before answering that you understand `hakoniwa-business-pack`, read these files
in order:

1. `AGENTS.md`
2. `docs/hakoniwa-base-ecosystem-ja.md`
3. `docs/hakoniwa-component-asset-guide-ja.md`
4. `catalog/index.yaml`
5. `catalog/schema.yaml`
6. `docs/hakoniwa-runtime-primer.md`
7. relevant `catalog/components/*.yaml`
8. `recipes/README.md`
9. relevant `recipes/examples/*.yaml`
10. `foundation/README.md` for Foundation-aware local execution
11. `docs/hakoniwa-workspace-environment-ja.md` for the managed process environment

The documents have different responsibilities:

- **Base Ecosystem Guide** explains the shared Hakoniwa foundations and how PDU,
  Registry, Endpoint, Bridge, RPC, Core, and Conductor relate.
- **Component / Asset Guide** explains where major simulation, SDK, integration,
  visualization, and interaction components fit in the ecosystem.
- **Catalog** provides component-level facts, capabilities, interfaces,
  dependencies, and constraints.
- **Runtime Primer** explains the runtime rules needed to make a concrete
  composition executable.
- **Recipes** describe system compositions that combine those components.

Then answer in this shape:

```text
I have read:
- AGENTS.md: yes/no
- docs/hakoniwa-base-ecosystem-ja.md: yes/no
- docs/hakoniwa-component-asset-guide-ja.md: yes/no
- catalog/index.yaml: yes/no
- catalog/schema.yaml: yes/no
- docs/hakoniwa-runtime-primer.md: yes/no
- relevant component catalogs: <names or none>
- relevant recipes: <names or none>

Current understanding:
- what this repository is
- how the Hakoniwa ecosystem is structured
- where the relevant components fit
- what Hakoniwa runtime assumptions matter
- what can be proposed from catalog evidence
- what is feasible, verified, unknown, or blocked
```

Do not jump from "Can Hakoniwa do X?" to adjacent source repositories or local
execution. First understand the ecosystem and component roles, then use the
Catalog and Recipes. If no Recipe exists, propose a Recipe-shaped plan with
`feasibility` and `validation` states. Run build, fetch, install, launch, GUI,
browser, or server commands only after the user asks for local execution.

For Hakoniwa Python workflows, assume Python 3.12 or later (3.14 recommended) unless a Recipe explicitly
verifies another version. `hakopy` comes from `hakoniwa-core-pro`; `hakoniwa-pdu`
comes from `pip install hakoniwa-pdu`. Verify both in the same Python 3.12 or later
environment before running SHM/PDU demos.

Foundation-aware Recipes use an OS-independent child-shell lifecycle. Start
from the Business Pack root:

```bash
python tools/workspace.py enter
```

Confirm the `(hako)` prompt, then use the Recipe as the user-facing environment
contract:

```bash
python tools/recipe.py doctor --recipe <recipe.yaml>
python tools/recipe.py plan --recipe <recipe.yaml>
python tools/recipe.py configure --recipe <recipe.yaml>
```

`recipe.py` resolves Foundation component repositories and Recipe-local
repositories through one source contract. `plan` reports source actions such as
`clone`, `reuse`, `checkout`, or a required local input together with available
revision provenance. `configure` derives the same plan and applies it. Missing,
cloneable sibling repositories may be cloned; when a Recipe pins a full commit SHA,
a clean, non-overridden checkout may be synchronized to that revision. Dirty or
operator-overridden checkouts are not changed automatically. `configure` then
delegates Receipt inspection and component build/install to the Foundation engine
and installs Recipe Python requirements.

When an operator resolves experiment-specific Foundation capabilities before the
Foundation exists, pass that generated requirement file through the same flow:

```bash
python tools/recipe.py plan --recipe <recipe.yaml> \
  --foundation-requirements <generated-foundation-requirements.yaml>
python tools/recipe.py configure --recipe <recipe.yaml> \
  --foundation-requirements <generated-foundation-requirements.yaml>
```

The static Recipe remains the composition and source authority; only its
Foundation requirement input is replaced by the generated profile. `doctor`,
`plan`, `configure`, and guide status inspect the same selected requirements.

Distributed native binaries use the shared contract in
`schemas/native-runtime.yaml`. A component Catalog entry declares versioned
runtime profiles, managed runtimes, binary roles, and platform libraries. A
Recipe selects a profile and roles without naming `ldd`, `otool`, or an OS
package command. The common validator chooses the platform adapter, checks the
component-owned source contract for Catalog drift, and reports both declared
and undeclared unresolved libraries before launch.

Direct `foundation.py` commands are retained for component, CI, and
Foundation-maintainer work. They assume source trees have already been resolved;
a missing build source fails early and points back to `recipe.py configure`.

Recipes with a generated Launcher are started through the same entry point:

```bash
python tools/recipe.py launch --recipe <recipe.yaml>
```

This uses the Foundation Python and the resolved Recipe environment without
falling back to system-installed binaries or libraries.

After stopping any Recipe-owned Launcher session, leave the child shell with:

```bash
exit
```

See [`foundation/README.md`](foundation/README.md) for the Receipt-based reuse
contract and [`docs/hakoniwa-foundation-recipe-design-ja.md`](docs/hakoniwa-foundation-recipe-design-ja.md)
for the design. `bash tools/doctor.bash` remains the legacy common preflight for
Recipes that still explicitly use a system-installed Hakoniwa environment.

Use [`docs/hakoniwa-workspace-environment-ja.md`](docs/hakoniwa-workspace-environment-ja.md)
to select the Foundation-owned Python, binaries, libraries, and Core
configuration without inheriting ambient Python discovery state. `exit` only
leaves the Workspace shell; it does not replace a Recipe's `stop` operation.

## 箱庭コアの更新（アップグレード）

箱庭コア（hakoniwa-core-cpp / hakoniwa-core-pro / hakoniwa-pdu-python）を新しくするときの手順です。持ち主が死んだ鍵を検出するコア（hakoniwa-core-cpp#62、`hako-cmd` 1.1.0 以降）からは、古いコアが残した共有メモリのファイルがあると、起動を止めて知らせます。

1. 動いている Recipe をすべて止める（各 Recipe の停止の手順。例：`urban_mobility.py stop`。Launcher のセッションが残っていないこと）
2. 対象コンポーネントの Git checkout を目的のリビジョンに揃え、Workspace の中で `foundation.py update` を実行する。Receipt とローカル HEAD を比較し、変更したコンポーネントとインストール済みの依存コンポーネントを、既存の依存順でクリーンビルドします。Git fetch / pull / checkout は自動で行いません。ソースの場所は `catalog/foundation-components.json` の `source`（Business Pack checkout からの相対パス）に従います。別の場所に worktree を作る場合も、既定の兄弟リポジトリ配置を維持するか、適切な `--catalog` を指定してください。

   ```bash
   # 計画だけ確認（Workspace 外からでも可）
   python tools/foundation.py update --recipe <recipe.yaml> --dry-run
   # 実際に更新
   python tools/workspace.py run -- python tools/foundation.py update --recipe <recipe.yaml>
   ```

   同じリビジョンでも強制更新したい場合は `--force hakoniwa-core-pro` などを追加します。更新対象の checkout に未コミットの追跡ファイルや submodule の変更がある場合は停止します。既存のインストール済み capability / build limit を維持し、Recipe がそれらを縮小する場合は明示的な `build` を要求します。既存の `build` / `configure` の動作は変わりません。

   Urban、Camera PRO の兄弟リポジトリと `work/recipes` の DLL の写しを SHA-256 で比較します。対象は Receipt に個別記録された DLL と、`shakoc.dll` / `hako.dll` / `assets.dll` / `hakoniwa_pdu_endpoint*.dll` です。別の配置は `--consumer-dir <path>` を追加します。`--dry-run` でも現在インストール済みの DLL との比較を行い、ビルド予定がない場合も警告します（更新後の DLL との比較は実際の更新後に行います）。警告が出たら所有コンポーネントの手順で再ビルド／configure してください（自動上書きはしません）。実行／dry-run ともに終了コード 1 は DLL の要確認、2 は更新・検査エラーです。更新はインプレースなので、失敗時は利用を再開せず原因を直して再実行してください。
3. 更新後に既存の共有メモリの更新処理を実行します。`workspace.py enter` / `run` でも従来どおり確認します。

この処理では、共有メモリの置き場所（`work/foundation/runtime/mmap`）が今のコアのものかを確かめます。前のコアのファイルが残っていて、Launcher が動いていなければ、`work/foundation/runtime/mmap-upgrade-<日時>/` に移して（証拠として新しい 3 つまで残す）、今のコアの印を付けます。Launcher が動いているときは何も移さず、止めてから入り直すよう表示します。

- 同じ置き場所で新旧のコアを混ぜて使うことはできません（古い Foundation や、別に入れた古いコアを同じ置き場所で動かさない）
- 走行中にプロセスが落ちて鍵が残った場合（`hako-cmd check` が `ABORT`）は、これとは別に、すべて止めてから `hako-cmd recover` で片付けます。Launcher は証拠を残すため、自動では片付けません
- 詳しくは [`docs/hakoniwa-workspace-environment-ja.md`](docs/hakoniwa-workspace-environment-ja.md) の「コアの更新と共有メモリの置き場所」

## 箱庭で、何をしたいですか？

箱庭には、MuJoCo、Godot、PDU、Endpoint、Conductor、Foxglove など、
シミュレーションを構成するためのさまざまな部品があります。

箱庭をよく知っている人であれば、

> 「これとこれを組み合わせれば、こんなことができそう」

と考えることができます。

しかし、箱庭を知らない人や、シミュレーション技術に詳しくない人、
自分でシステムを構築することが難しい人にとっては、

> 「箱庭は面白そうだけど、難しい」

で終わってしまうことがあります。

私たちは、むしろそうした人たちにこそ箱庭を使ってほしいと考えています。

`hakoniwa-business-pack` は、箱庭のコンポーネントを **Catalog** として整理し、
それらを組み合わせて「やりたいこと」を実現する方法を **Recipe** として蓄積するためのリポジトリです。

AIと対話しながら、

1. ユーザーの「やりたいこと」を整理する
2. 箱庭エコシステムと主要コンポーネントの位置付けを理解する
3. 箱庭カタログから必要な部品を探す
4. 部品を組み合わせたプロダクトレシピを作る
5. 現在の箱庭部品で実現可能かを確認する
6. 可能であれば動作する最小デモを作る
7. デモから実際のプロダクトやサービスへつなげる

という流れを目指します。

---

## Concept

```text
User Goal
   |
   v
Ecosystem Guide
   |
   v
Component / Asset Guide
   |
   v
Hakoniwa Catalog
   |
   v
User <-> AI
   |
   v
Hakoniwa Product Recipe
   |
   v
Demo
   |
   v
Product / Service
```

従来の問いは、

> 箱庭で何ができますか？

でした。

このリポジトリでは、問いを逆にします。

> **あなたは箱庭で何をしたいですか？**

その問いに対して、AIと箱庭が伴走しながら、
必要な部品と実現までの道筋を一緒に考えます。

---

## Guides

### Base Ecosystem Guide

[`docs/hakoniwa-base-ecosystem-ja.md`](docs/hakoniwa-base-ecosystem-ja.md) は、
箱庭を構成する共通基盤とその関係性を説明します。

主な対象は次のとおりです。

- PDU / PDU Registry
- MBody Registry
- PDU Endpoint
- PDU Bridge Core
- PDU RPC
- Core PRO
- Hakoniwa Conductor / Conductor Light
- JSON を中心とした宣言型のシステム構成

### Component / Asset Guide

[`docs/hakoniwa-component-asset-guide-ja.md`](docs/hakoniwa-component-asset-guide-ja.md) は、
Catalog にある主要コンポーネントがエコシステムのどこに位置するかを説明します。

たとえば、次のような関係を扱います。

- PDU Registry: 情報モデル
- MBody Registry: 身体モデルと MuJoCo / Godot 向け変換
- Envsim: 環境・世界モデル、PLATEAU 等からの変換
- MuJoCo / Godot / Hakoniwa Drone: シミュレーション実行
- PDU Python / JavaScript: アプリケーション SDK
- PDU ROS: PDU と ROS 2 message の軽量な実行時変換ブリッジ
- Foxglove / Three.js / Scratch: 観測、可視化、インタラクション

### City World Web UI Guide

[`docs/city-world-web-ui-guide-ja.md`](docs/city-world-web-ui-guide-ja.md) は、
ブラウザでPLATEAUの対象範囲を診断し、表示用GLBと物理用MuJoCo MJCFを生成・確認・取得する
City World Web UIの起動方法と操作手順を説明します。

City Worldの用途ごとに正しいRecipeを選ぶときは、まず
[`docs/city-world-recipes-ja.md`](docs/city-world-recipes-ja.md)を参照してください。

### Athrill RH850 と CAN 通信

| Recipe | できること |
| --- | --- |
| [RH850/F1x 版のビルド](recipes/examples/athrill-rh850-build.yaml) | macOS または Linux で、CAN 通信に対応する Athrill3 を作ります。 |
| [2 台の電子制御ユニットと Raspberry Pi 4](recipes/examples/athrill-rh850-two-ecus-can.yaml) | 同じ CAN バスで受け取った数値を ROS 2 に渡し、2 回の実行結果を比較します。 |

準備から画面の見方までを [日本語ガイド](docs/athrill-two-ecus-can-guide-ja.md) にまとめています。

### Athrill PX4 Guides

Athrill 上の PX4 で x500 を飛ばし、ブラウザの 3D ビューと、必要なら並べて Hawkeye で見る手順です。
機体の物理演算で二つに分かれます。

- [`docs/athrill-px4-hakoniwa-guide-ja.md`](docs/athrill-px4-hakoniwa-guide-ja.md): 箱庭ドローン（MuJoCo）
- [`docs/athrill-px4-gazebo-guide-ja.md`](docs/athrill-px4-gazebo-guide-ja.md): Gazebo（gz-sim 10）

二つの速さを比べた結果は
[`docs/athrill-px4-physics-speed-ja.md`](docs/athrill-px4-physics-speed-ja.md) にあります。

どちらも macOS と WSL2 用です。Windows ネイティブは
[`docs/athrill-px4-hawkeye-guide-ja.md`](docs/athrill-px4-hawkeye-guide-ja.md)（Hawkeye のみ、未検証）を参照してください。

### City World Windows Portable Workspace

[`docs/windows-portable-city-world-workspace-ja.md`](docs/windows-portable-city-world-workspace-ja.md) は、
Windows x64向けに構築済みBusiness Pack Workspace、Envsim、PDU JavaScript、
portable Python runtimeを一つのZIPへまとめ、利用者が展開後
`start-city-world.bat`だけでCity World Web UIを起動する配布方法を説明します。

---

## Building Blocks

現在、箱庭ビジネスパックでは以下のようなコンポーネントを扱います。
正確で最新の一覧は `catalog/index.yaml` を参照してください。

### Simulation Core

- `hakoniwa-core-pro`
- `hakoniwa-conductor`
- `hakoniwa-conductor-light`

### Physics / Environment / Domain

- `hakoniwa-mujoco-robots`
- `hakoniwa-envsim`
- `hakoniwa-drone-core`

### Visualization / Interaction

- `hakoniwa-godot`
- `hakoniwa-pdu-foxglove`
- `hakoniwa-threejs-drone`
- `hakoniwa-scratch`

### Communication / Integration

- `hakoniwa-pdu-endpoint`
- `hakoniwa-pdu-bridge-core`
- `hakoniwa-pdu-rpc`
- `hakoniwa-pdu-ros`

### Data / Body Model

- `hakoniwa-pdu-registry`
- `hakoniwa-mbody-registry`

### Language SDKs

- `hakoniwa-pdu-python`
- `hakoniwa-pdu-javascript`

このリストは固定ではありません。
新しい箱庭コンポーネントが増えれば、Catalog に追加していきます。

---

## Catalog

Catalog は、各コンポーネントについて、たとえば次の情報を整理します。

- 何ができるか
- 何ができないか
- 入力と出力
- 必要な依存関係
- 接続できる他のコンポーネント
- 対応プラットフォーム
- 必要な計算リソース
- GPU の必要性
- 典型的なユースケース
- 既知の制約
- 利用可能なデモ

AIや人間がCatalogを参照することで、

> 「この要求なら、どの箱庭部品を使えばよいか」

を判断できる状態を目指します。

---

## Recipe

Recipe は、ユーザーの「やりたいこと」を実現するための、
箱庭コンポーネントの組み合わせ方です。

例えば、

> MuJoCoで動くロボットにカメラを追加して、その画像を外部ツールで可視化したい

という要求に対して、

```text
Robot Model
    |
    v
hakoniwa-mbody-registry
    |
    v
hakoniwa-mujoco-robots
    |
 Camera PDU
    |
    v
hakoniwa-pdu-endpoint
    |
    v
Visualization
```

のような構成をRecipeとして表現します。

Recipeには、単なるコンポーネント一覧だけでなく、次のような情報を記述します。

- ユーザーの目的
- 構成
- 採用したコンポーネント
- 各コンポーネントの役割
- 接続方法
- 実現可能性
- 不足している機能
- 必要な追加開発
- 最小デモの作り方

### Recipe orchestration の現在の考え方

> **2026年10月時点の設計整理です。**
> これは現時点の Business Pack における考え方を説明するものであり、
> 将来の実装や個別 Recipe / Component の操作語彙まで固定する恒久仕様ではありません。

Business Pack の generic Recipe orchestration では、Recipe に記述された構成、
依存関係、実行環境への要求を **Desired State** として扱います。
`tools/recipe.py` は、その Desired State と現在状態の関係を、
`doctor`、`plan`、`configure` の三つの操作に分けて扱います。

- **`doctor`**: 現在状態を診断します。Foundation、Recipe-local dependency、
  生成済み runtime などが Recipe の要求を満たしているかを確認する
  read-only な操作で、必要なタイミングでいつでも実行できます。
- **`plan`**: Recipe を構築するために必要な操作を、現在状態との差分から
  副作用なしで導出・表示します。source の `clone` / `reuse` / `checkout`、
  Foundation の build/install action、Recipe Python requirements、
  runtime materialization などが計画対象です。
- **`configure`**: `plan` と同じ計画生成処理を内部で実行し、
  その時点で導出された計画を実際に適用します。明示的な `plan` コマンドの
  事前実行は必須ではありません。また、以前表示した Plan を保存して再利用するのではなく、
  `configure` 開始時に現在状態から Plan を再導出します。適用後は `doctor`
  相当の診断を行い、Recipe の要求が満たされたかを再確認します。

概念的には次の関係です。

```text
Recipe requirements + Current State
  |
  +-- doctor --> diagnosis
  |
  +-- plan ----> Derived Plan (read-only preview)

configure
  -> derive the same kind of Plan from the current state
  -> apply the Plan
  -> doctor
```

この節でいう `doctor` / `plan` / `configure` は、
**`tools/recipe.py` が提供する generic Recipe orchestration の操作**を指します。
Component repository の `tools/hako.py` や、`tools/recipe/*.py` にある
Recipe 固有 operator が同じ名前のコマンドを持つ場合でも、それらは各レイヤが
所有する局所的な lifecycle / operation です。現時点では、それらの語彙や内部実装を
この三操作へ一律に統一することは目的としていません。

### Recipeの操作ガイドを生成する

一般ユーザーはRecipe YAMLを直接読み解く必要はありません。利用したいRecipeを
指定すると、目的、構成、Foundation状態、必要なコマンド、人の操作、停止方法を
まとめた`index.html`を生成できます。

```bash
python3 tools/recipe.py guide --recipe recipes/examples/<recipe-id>.yaml
```

生成先はRecipe IDから一意に決まります。

```text
work/recipes/<recipe-id>/index.html
```

既定ブラウザで同時に開く場合は`--open`を付けます。

```bash
python3 tools/recipe.py guide \
  --recipe recipes/examples/<recipe-id>.yaml \
  --open
```

このコマンドは説明ページを生成するだけで、Recipe内のコマンドを実行しません。
Foundationが未準備の場合もページは生成され、Recipe共通の`doctor`、`plan`、`configure`や
Recipe固有の`configure`以降の手順をページ内で確認できます。
Recipe固有の`configure`は、同じ`index.html`を解決済みパスや生成物を含む
実行ガイドへ更新する場合があります。

Recipe固有の実行ツールは、FoundationやCatalogを管理する汎用ツールと区別して
[`tools/recipe/`](tools/recipe/README.md)に配置します。ROS 2 Service / Actionの
4方向サンプルも、このディレクトリのツールから共通の
`configure -> build -> doctor -> start -> smoke -> status -> stop`操作で実行します。

---

## Runtime Primer

Catalog は部品表、Recipe は構成書です。
ただし、箱庭のRecipeを実際に動かすには、その下にあるランタイムの定石も理解する必要があります。

[`docs/hakoniwa-runtime-primer.md`](docs/hakoniwa-runtime-primer.md) では、次のような実行時の前提を整理しています。

- 箱庭コアランタイムと共有メモリを利用する構成
- `pdutypes` と `pdudef` の役割
- プロセス起動とシミュレーション時刻開始の違い
- Conductor のランタイム所有関係
- Hakoniwa Launcher の `before_start` / `after_start`
- 外部クライアントが PDU / Bridge / RPC で参加する形
- 長時間プロセスの停止、cleanup、検証観点

PDU や Registry、Endpoint、Bridge、RPC、Core / Conductor の概念的な位置付けは、
Runtime Primer ではなく Base Ecosystem Guide を参照してください。

### Foundation / Recipe Design

[`docs/hakoniwa-foundation-recipe-design-ja.md`](docs/hakoniwa-foundation-recipe-design-ja.md) は、
複数のRecipeから再利用するローカルFoundationと、個別Recipeが宣言する
Foundation要求・固有configure設定の責務分離を定義します。

FoundationはBusiness Pack配下へクロスプラットフォームにインストールし、
Core共通設定とmmapを含めて複数Recipeから共有します。インストール済み
バイナリのbuild情報とRecipe要求を比較して、再利用または必要範囲だけの
再構築を判断する設計です。

Foundationを実行時のprocess環境として選択する方法は、
[`docs/hakoniwa-workspace-environment-ja.md`](docs/hakoniwa-workspace-environment-ja.md)
で説明します。対話shell、activation script、非対話command、module originの
検証を同じWorkspace Environment契約で扱います。

Foundation componentへ新しい外部機能を追加・公開するときは、
[`docs/foundation-component-release-checklist-ja.md`](docs/foundation-component-release-checklist-ja.md)
に従い、version、Capability、Receipt、smoke、Catalog、Recipeを一つの
リリース契約として更新します。

MuJoCoの版を上げるときは、
[`docs/mujoco-dependent-repo-tree-ja.md`](docs/mujoco-dependent-repo-tree-ja.md)
に、依存するリポジトリ、更新の順番、テストと合格の条件をまとめています。

### Demo Recording Runbook

[`docs/demo-recording-runbook-ja.md`](docs/demo-recording-runbook-ja.md) は、
検証済みデモを動画素材として録画するための実行手順です。

現在は次のデモを対象にしています。

- FR5 アーム
- AgileX Tracer
- Unitree Go1
- Hakoniwa Drone

録画前の `git status` 確認、Python 環境、Conductor / asset / `hako-cmd start`
の順序、各デモの成功サイン、停止方法をまとめています。

---

## Demo

Recipe が実際に成立することを確認できる場合は、最小構成の Demo を作ります。

```text
Idea
  |
  v
Ecosystem / Component Map
  |
  v
Catalog Search
  |
  v
Recipe
  |
  v
Demo
  |
  v
Product
```

Demo は単なるサンプルではありません。

そのRecipeが、

> **「現在の箱庭コンポーネントを使って本当に実現できる」**

ことを示す Proof of Concept です。

確認されたRecipeとDemoを蓄積することで、
次のユーザーはより短い時間で同じ価値を利用できるようになります。

---

## Repository Structure

```text
hakoniwa-business-pack/
├── catalog/
│   └── component definitions
│
├── docs/
│   ├── hakoniwa-base-ecosystem-ja.md
│   ├── hakoniwa-component-asset-guide-ja.md
│   ├── hakoniwa-runtime-primer.md
│   └── demo-recording-runbook-ja.md
│
├── recipes/
│   └── product recipes
│
├── demos/
│   └── runnable minimal demonstrations
│
├── usecases/
│   └── user problems and ideas
│
├── AGENTS.md
└── README.md
```

Catalog や Recipe は、AIから扱いやすい YAML / JSON などの機械可読形式を中心に管理します。

---

## Goal

このプロジェクトのゴールは、箱庭に詳しい人を増やすことだけではありません。

**箱庭に詳しくなくても、自分の「やりたいこと」からシミュレーションを作り始められること。**

そして、

```text
問い
 ↓
AIとの対話
 ↓
Ecosystem / Component Map
 ↓
Catalog
 ↓
Recipe
 ↓
Demo
 ↓
Product
```

という流れを作ることです。

箱庭の技術資産を、ユーザーにとって意味のあるプロダクトやサービスへ変換する。

それが `hakoniwa-business-pack` の目的です。
