# City World Web UI 利用手順

## 1. この画面でできること

City World Web UIは、地図で選択した範囲のPLATEAUデータを診断し、
Hakoniwaで同じworld-frameを共有する次の成果物を生成するローカルWebアプリケーションである。

- 表示用: `city-world.glb`
- 物理シミュレーション用: `city-world.xml`（MuJoCo MJCF）
- 検証結果: `dataset-validation.json`
- 生成条件と来歴: `city-world-receipt.json`

ローカルのCityGMLファイルをブラウザへアップロードする画面ではない。
範囲診断では公式PLATEAU APIのcatalogを参照し、`City Worldを生成`したときだけ
対象のCityGMLとテクスチャを取得する。

どのRecipeを使うべきかは[`city-world-recipes-ja.md`](city-world-recipes-ja.md)を参照する。
プロトコル、生成処理、Collider分類などの詳細仕様は
[`city-world-generation-protocol-ja.md`](city-world-generation-protocol-ja.md)を参照する。

## 2. 前提

### 2.1 Windows Portable版

Windows x64向けに作成済みのportable packageを利用する場合は、Business Packの開発Workspaceを構築する必要はない。

```text
ZIPを展開
  -> start-city-world.bat
  -> ブラウザ起動
```

Python、Git、WSL、Dockerの追加インストールも不要である。portable packageの作成方法と配布物の構成は[`windows-portable-city-world-workspace-ja.md`](windows-portable-city-world-workspace-ja.md)を参照する。

### 2.2 Source checkoutから起動する場合

コマンドは`hakoniwa-business-pack`のルートで実行する。

- CPython 3.12 以上（推奨 3.14）、C++ build toolchain、Gitを利用できること
- PLATEAU API、CityGML、地図データへ接続できること
- 既定のTCP port `54210`とHTTP port `28008`が空いていること

### Windows: vcpkgをFoundationへ先に登録する

WindowsではCore-free PDU Endpointがvcpkgを必要とする。`configure`より**先**に、
使用するvcpkgをFoundationのtoolchainとして登録する。PowerShellのパスは通常どおり
バックスラッシュ1本で書く（`C:\\project\\vcpkg`ではなく`C:\project\vcpkg`）。

```powershell
python tools\foundation.py toolchain `
  --recipe-id city-world-web-ui `
  --vcpkg-root C:\project\vcpkg
```

この操作は`work\foundation\config\toolchain.json`へvcpkgの絶対パスを記録する。
以降のEndpoint build、Receipt検証、Foundationを利用する下流componentは同じ選択を参照する。
vcpkg未登録のWindows環境では、`configure`はComponent buildを開始する前に停止する。

`city-world-web-ui` Recipeの`configure`は、足りないEnvsim、PDU JavaScript、
PDU Python sourceを sibling checkoutとして取得し、Core-free PDU Endpointと
Foundation Pythonを構成する。既存checkoutを使う場合だけ、Envsimは
`HAKONIWA_ENVSIM_ROOT`、PDU JavaScriptは`HAKONIWA_PDU_JAVASCRIPT_ROOT`、
PDU Pythonは`HAKONIWA_PDU_PYTHON_ROOT`で指定できる。

Workspace自体の準備方法は
[`getting-started-ja.md`](getting-started-ja.md)と
[`hakoniwa-workspace-environment-ja.md`](hakoniwa-workspace-environment-ja.md)を参照する。

## 3. 起動

通常は、Web UI専用Recipeを構成してから、その専用入口でWorkerとWeb serverを
まとめて管理する。

```bash
python tools/workspace.py enter

# (hako) shell内
python tools/recipe.py plan --recipe recipes/examples/city-world-web-ui.yaml
python tools/recipe/city_world_web_ui.py configure
python tools/recipe/city_world_web_ui.py doctor
python tools/recipe/city_world_web_ui.py start --open-browser
```

起動に成功すると`Web UI : http://127.0.0.1:28008/`が表示される。
`--open-browser`で開かなかった場合は、このURLを手動で開く。

画面上部が`Worker接続済み`になれば操作できる。

## 4. City Worldを生成する

### 4.1 対象範囲を選ぶ

地図をクリックするか、中心マーカーまたは青い矩形をドラッグして中心を決める。
矩形四隅のハンドル、または入力欄で東西・南北の範囲を変更できる。

`N/S half extent`と`E/W half extent`は中心から各方向への距離である。
たとえば両方を`100 m`にすると、生成範囲は`200 m x 200 m`になる。
指定可能な値はそれぞれ`10–1000 m`である。

### 4.2 生成条件を選ぶ

初回は既定値のままでよい。

- `Building Physics Level`: 建物Colliderの詳細度。`0`が最軽量、既定の`3`が最詳細。
  Visualとテクスチャの詳細度には影響しない。
- `DEM未被覆領域`: 通常は`停止する（厳密・既定）`を使う。海や河川を含むためDEMが
  矩形全体を覆わない場合に限り、`標高0 mで補完（水面向け）`を検討する。
- Collider削減: すべてOFFが安全側の既定値。下の項目ほど削減が強く、
  `実験的`または最大5 cmの近似を含むため、必要性を確認して有効にする。

### 4.3 診断して生成する

1. `Capabilityを診断`を押す。
2. Building、Terrain、Road、Road markings、Bridgeの診断結果と推定取得量を確認する。
3. `生成候補あり`になったら`City Worldを生成`を押す。
4. `READY`または画面の`Generate成功`表示まで待つ。

診断だけではCityGML本体を取得しない。範囲や生成条件を変更した場合は、もう一度診断する。
生成中は画面に処理phaseと進捗が表示され、`生成をキャンセル`で中止できる。

## 5. 結果を確認・取得する

生成後、`生成結果`からjobを選択する。新しい結果が先頭に表示される。

- `Visual`: 表示用GLBを表示する。
- `Collider`: MJCFから作った確認用wireframe GLBを表示する。
- `3D Viewer`: 選択したレイヤーを画面下部に表示する。両方を重ねることもできる。
- `Download ZIP`: 検証済み成果物をまとめて取得する。
- `生成結果を削除`: 選択jobのZIP、GLB、MJCF、中間生成物を削除する。

Collider GLBは確認表示用であり、物理判定の正本は`city-world.xml`である。
`生成結果を削除`しても、再利用される共有CityGML cacheは削除されない。

ZIPには次の固定パスで成果物が入る。

```text
visual/city-world.glb
physics/city-world.xml
validation/dataset-validation.json
receipt/city-world-receipt.json
```

サーバー上ではjobごとの全成果物を次に保存する。

```text
work/recipes/city-world-web-ui/runtime/jobs/<job-id>/
  build/world/
    city-world.glb
    city-world.xml
    dataset-validation.json
    city-world-receipt.json
  artifacts/
    city-world-<job-id>.zip
  viewer/
    city-world.glb
    city-world-colliders.glb
  generation.log
```

共有cacheは`work/recipes/city-world-web-ui/runtime/cache/plateau-citygml/`に保存する。
Launcherを停止してもjobと共有cacheは残る。
Windows Portable版では共有cacheを`%LOCALAPPDATA%\Hakoniwa\cache\plateau-citygml\`に置く。

### 5.1 ディスク容量を整理する

生成後に必要なのは`build/world/`、`build/components/`、`viewer/`、`artifacts/`だけである。
Urban MobilityのCity登録やPortable packageも`build/source/`は参照しない。
PLATEAUの生CityGML（jobの`build/source/`）と共有cacheは生成時にだけ使う。

`build/source/`のGMLは可能な限り共有cacheへのhardlinkとして作られる。
両者は同じディスク領域を共有するため、片方だけ削除してもほとんど空かない。
次のコマンドはhardlinkを考慮した「実際に空く容量」を表示する。

```bash
python tools/recipe/city_world_web_ui.py cache-status
```

`cache-clean`は既定でdry runであり、`--apply`を付けたときだけ削除する。

```bash
# 何が削除されるかを確認する
python tools/recipe/city_world_web_ui.py cache-clean --job-sources --source-cache
# 実際に削除する
python tools/recipe/city_world_web_ui.py cache-clean --job-sources --source-cache --apply
```

| オプション | 削除対象 | 影響 |
|---|---|---|
| `--job-sources` | 完了jobの`build/source/` | 生成済みWorld、ZIP、Viewer表示、City登録に影響しない。`hako.py build --offline`による再buildはできなくなる |
| `--source-cache` | 共有cacheの`objects/`（CityGMLと建物テクスチャ） | 次回生成時に再downloadする |

安全のため次の規則を守る。

- `artifacts/result-manifest.json`が無いjob、または`.job-backups/`に退避中のjobは
  生成中とみなし、そのjobの`build/source/`を削除しない。
- 生成中のjob、`.job-backups/`、共有cache内の`.part`（download中）が一つでもあれば、
  共有cacheは削除しない。
- `build/world/`、`build/components/`、`viewer/`、`artifacts/`は削除対象に含めない。

`--json`を付けると同じ内容をJSONで出力する。
jobそのものを消す場合はWeb UIの`生成結果を削除`を使う。
Urban Mobility側の高さcacheは`hakoniwa-urban-mobility`の
`tools/urban_assets.py prune-cache`で整理する。

## 6. 状態確認と停止

```bash
python tools/recipe/city_world_web_ui.py status
```

```bash
python tools/recipe/city_world_web_ui.py stop
```

このLauncherはCoreを必要としない`activate-only`構成であり、操作に
`hako-cmd start/stop/reset`は使わない。

Launcherのsession、設定、ログは次に保存する。

```text
work/recipes/city-world-web-ui/launcher/
  city-world.launch.json
  launcher-session.json
  logs/
    worker.out
    worker.err
    web.out
    web.err
```

## 7. 主な起動オプション

| オプション | 既定値 | 用途 |
|---|---:|---|
| `--parallel-workers` | `8` | source取得と独立component生成の並列数（1–16） |
| `--dem-parallel-workers` | `4` | DEM source抽出のprocess数（1–4） |
| `--building-physics-workers` | `4` | 建物Physicsのsource GML解析・三角形化のprocess数（1–8） |
| `--terrain-spacing-m` | `auto` | 地形grid間隔。`2`、`5`、`10`、`auto` |
| `--max-download-gib` | `8.0` | 1回の生成で許可する推定download量の上限 |
| `--worker-port` | `54210` | WorkerのWebSocket port。現在の同梱UIでは既定値を使う |
| `--web-port` | `28008` | Web UIのHTTP port |

広い範囲では、まず`--terrain-spacing-m auto`を使う。`auto`は推定sample数に応じて
`2 m`、`5 m`、`10 m`から選択する。並列数や地形間隔を変える場合は、Launcherを一度停止して
新しいオプションで起動し直す。

```bash
python tools/recipe/city_world_web_ui.py start \
  --parallel-workers 6 \
  --dem-parallel-workers 4 \
  --building-physics-workers 4 \
  --terrain-spacing-m auto \
  --open-browser
```

## 8. トラブルシュート

### Workerへ接続できない

`launcher status`を確認し、次のログを見る。

```text
work/recipes/city-world-web-ui/launcher/logs/worker.err
work/recipes/city-world-web-ui/launcher/logs/web.err
```

HTTP port `28008`が使用中なら、停止後に`--web-port`を変更して起動する。
同梱UIの接続先WebSocketは現在`127.0.0.1:54210`であるため、`--worker-port`だけを
変更しても画面は接続できない。Worker側の`54210`を空けてから再起動する。

### 診断が`SELECTION_UNAVAILABLE`になる

選択範囲に利用可能なPLATEAUデータがない。中心または範囲を変更して再診断する。
個別featureの404は、そのfeatureが対象区画に存在しないという診断結果であり、必ずしも通信障害ではない。

### 推定download量の上限で拒否される

まず範囲を小さくする。ディスク容量と通信量を確認したうえで必要な場合だけ、
Launcher起動時の`--max-download-gib`を明示的に変更する。

### DEM未被覆で停止する

海・河川の水面を含むことが原因と確認できる場合は、画面で
`標高0 mで補完（水面向け）`を選び、診断からやり直す。内陸の欠損まで0 mになる可能性が
あるため、単に生成を通す目的では使用しない。

### 生成に失敗する

画面の`通信ログ`とjobの`generation.log`を確認する。jobの記録は次にある。

```text
work/recipes/city-world-web-ui/runtime/jobs/<job-id>/
```

詳細なstatus遷移、生成policy、手動2-terminal起動、成果物contractは
[`city-world-generation-protocol-ja.md`](city-world-generation-protocol-ja.md)を参照する。
