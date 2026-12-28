# 3D 流程如何運作

[English](3d-pipeline.md) | 繁體中文

可以把它想成畫室裡的木頭人偶：每段身體先用幾顆球表示，把關節轉到預設角度，再把相機放到房間裡。實作只有 Python 與 Pillow，沒有使用 3D 引擎。程式產生幾何姿勢參考，再由影像模型畫成灰模姿態卡或穿好衣服的角色。

## 具體範例：`stand-hand-hip`

2026-12-11 的測試使用預設 164 公分身材。`skeleton.pose_body` 算出的長度如下，四捨五入後與測試 brief 一致：

| 部位 | 精確長度（公分） | 四捨五入（公分） |
|---|---:|---:|
| 大腿 | 38.376 | 38.4 |
| 小腿 | 35.796 | 35.8 |
| 上臂 | 30.504 | 30.5 |
| 前臂 | 23.944 | 23.9 |
| 手 | 17.712 | 17.7 |

預設的右腿是 `raise=12`、`dir=30`、`twist=0`、`knee=18`、`ankle=0`。正向運動學與接地完成後，右腳跟離地 2.944 公分，腳尖接地。左腳跟與腳尖都離地 0.929 公分，在 1.5 公分接地容差內，被判定為整個腳底著地。兩腳踝的水平距離是 24.096 公分，文字四捨五入成 24 公分。左腳是唯一被判定為全腳底著地的腳，所以文字寫重心在左腳；這是判斷規則，沒有模擬平衡。

接地會把整個身體與手持道具幾何的最低點移到地板上，不會分別解出雙腳都貼地的位置，所以左腳底仍有約 0.9 公分的間隙。

整條流程是身材規格 → 骨長 → 關節座標 → 各段表面 → 相機 → 投影像素與量測 → 提示文字與有順序的參考圖。

## 1. 身材規格轉成骨長

[`skeleton.py`](../scripts/character_image/skeleton.py) 的 `pose_body(s)` 將身高比例與頭高換成身體標記點及固定骨長。執行前，`body.validate_spec` 會補上示意預設值。164 公分身材的名目髖關節高度為 81.672 公分，算法是 `crotch + 0.6 × (hip − crotch)`。大腿終點是膝蓋標記點，小腿終點是名目離地 7.5 公分的腳踝標記點。手臂與手則使用固定的身高比例。

`pose_body` 原始碼節錄：

```python
def pose_body(s):
    h, hh = s['height_cm'], s['head_h_cm']
    crotch, hip = h*s['crotch_pct'], h*s['hip_pct']
    hj = crotch + .6*(hip-crotch)
    return dict(hj=hj, crotch=crotch, hip=hip, waist=h*s['waist_pct'], chest=h*.725, shoulder=h-hh*1.48,
        neck=h-hh*1.28, chin=h-hh, top=h, thigh=hj-h*s['knee_pct'], shank=h*s['knee_pct']-7.5,
        upper_arm=h*.186, forearm=h*.146, hand=h*.108)
```

這些尺寸定義尚未擺姿勢的模型。關節彎曲後，終點高度會變，但骨長保持固定。

## 2. 關節角度轉成 3D 座標

[`skeleton.py`](../scripts/character_image/skeleton.py) 的 `pose_scene(pose, s)` 從骨盆原點往外做正向運動學（FK）。中立座標的 +x 是人物本人的左邊，+y 向上，+z 向前；`common.SIDES` 將左側設為 +1、右側設為 -1。座標與半徑單位是公分，旋轉輸入單位是度。

`rx`、`ry`、`rz` 建立旋轉矩陣，`mat` 依參數順序相乘，`vec` 將結果套到向量。身體座標框架是 `mat(ry(yaw), rx(pitch), rz(roll))`。脊椎前後彎、扭轉與側彎各拆成兩次一半的旋轉，分別沿臀到腰、腰到上半身傳遞。頭部再接上自己的 yaw、pitch 與 roll。

`swing(side, lift, direction, twist)` 組合的是 `mat(ry(side*direction), rx(-lift), ry(-side*direction), ry(side*twist))`。`raise` 控制抬起幅度，`dir` 決定擺動平面，`twist` 沿肢體初始軸旋轉。子節點繼承父節點旋轉；大腿擺好後才彎膝，小腿之後才轉腳踝。手臂依肩 → 肘 → 腕 → 手傳遞，但肘與腕使用負的 x 軸旋轉，腿的膝與踝則使用正值。

`pose_scene` 腿部鏈原始碼節錄：

```python
        l, chain = j[f'{name}_leg'], f'{name}_leg'
        hip = vec(r0, (sgn*s['hip_w']*.245, 0, 0))
        rt = mat(r0, swing(sgn, l['raise'], l['dir'], l['twist']))
        knee = add(hip, vec(rt, (0, -d['thigh'], 0)))
        rs = mat(rt, rx(l['knee']))
        calf = add(knee, vec(rs, (0, -12, 0)))
        ankle = add(knee, vec(rs, (0, -d['shank'], 0)))
        ra = mat(rs, rx(l['ankle']))
        fr = s['ankle_d']*.32
        heel = add(ankle, vec(ra, (0, -(7.5-fr), -s['foot_length']*.2)))
        toe = add(ankle, vec(ra, (0, -(7.5-fr*.75), s['foot_length']*.78)))
        feet[name] = {'heel': (heel, fr), 'toe': (toe, fr*.75), 'ankle': ankle,
```

[`common.py`](../scripts/character_image/common.py) 的 `POSE_RANGES` 定義身體與關節參數的驗證範圍。`poses.validate_pose` 會把 arm／leg 規則套到左右兩側。這些數值群組未提供的值，由 `common.pose_numbers` 補成 0。

範圍原始碼節錄（除 `airborne_cm` 外皆為度）：

```python
LIMB = {'raise': (0, 180), 'dir': (-180, 180), 'twist': (-180, 180)}

POSE_RANGES = {
    'camera': {'yaw': (-180, 180), 'pitch': (-85, 85)},
    'body': {'yaw': (-180, 180), 'pitch': (-180, 180), 'roll': (-90, 90), 'airborne_cm': (0, 80)},
    'spine': {'flex': (-60, 110), 'twist': (-60, 60), 'side': (-45, 45)},
    'head': {'yaw': (-90, 90), 'pitch': (-60, 60), 'roll': (-40, 40)},
    'arm': {**LIMB, 'elbow': (0, 160), 'wrist': (-80, 80)},
    'leg': {**LIMB, 'knee': (0, 165), 'ankle': (-40, 80)},
}
```

## 3. 球體轉成表面，再處理地板與支撐物

`pose_scene` 為肢體端點與中間點附上半徑。軀幹使用橢圓環，頭部使用取樣橢球，臉部方向以楔形標記。多數肢體段由兩到三顆球定義膠囊或漸細的體積。每隻腳以腳跟球與腳尖球表示，渲染的腳部段另外包含腳踝球。

![stand-hand-hip 的關節與球體幾何](images/3d-joints.jpg)

透視渲染會呼叫 [`mesh.py`](../scripts/character_image/mesh.py) 的 `surface_mesh(balls)`，用 `skeleton.ellipsoid` 為非零半徑的球取樣，半徑為零的點直接保留，再建立 3D 凸包。程式從四面體開始，逐點移除朝向新點的面，再用新三角形封住邊界。共平面點集合不會產生三角表面。每個非退化的身體段有封閉凸表面；整個人體仍是互相重疊的分段，沒有合成單一無縫解剖網格。另一個 `mesh.hull` 是二維凸包工具，正交路徑用它填滿投影圓的外輪廓。

`surface_mesh` 逐點建立凸包的原始碼節錄：

```python
    faces = [face(a, b, c), face(a, b, d), face(a, c, d), face(b, c, d)]
    for i, p in enumerate(points):
        visible = [f for f in faces if dot(cross(add(points[f[1]], mul(points[f[0]], -1)),
            add(points[f[2]], mul(points[f[0]], -1))), add(p, mul(points[f[0]], -1))) > 1e-7]
        if not visible: continue
        edges = set()
        for x, y, z in visible:
            for u, v in ((x, y), (y, z), (z, x)):
                if (v, u) in edges: edges.remove((v, u))
                else: edges.add((u, v))
        gone = set(visible)
        faces = [f for f in faces if f not in gone] + [face(u, v, i) for u, v in sorted(edges)]
    return points, faces
```

![由關節幾何建立的封閉分段網格](images/3d-mesh.jpg)

接地在 `skeleton.pose_scene` 執行，早於相機渲染建立表面。程式找出身體與手持道具所有 `center_y − radius` 的最小值，再整體平移，讓最低點等於 `body.airborne_cm`。腳部量測點與肢體根節點也套用同一個位移。

接地原始碼節錄：

```python
    lift = b['airborne_cm'] - min(p[1]-r for pt in parts for p, r in pt['balls'])
    shift = (0, lift, 0)
    for pt in parts: pt['balls'] = [(add(p, shift), r) for p, r in pt['balls']]
    for foot in feet.values():
        foot['ankle'] = add(foot['ankle'], shift)
        for end in ('heel', 'toe'):
            p, r = foot[end]
            foot[end] = (add(p, shift), r)
    roots = {k: add(v, shift) for k, v in roots.items()}
    pelvis = shift
```

支撐物在平移後加入。`seat` 是灰色方塊，頂面跟隨標記為 `seat` 的部位最低表面，包括下半軀幹與大腿上段。`wall` 依身體 yaw 放在軀幹與頭部後方；`mat` 是依身體範圍決定尺寸的薄方塊。它們提供參考幾何，沒有解碰撞或接觸約束。`describe.SUPPORT_TEXT` 要求姿態與融合階段維持灰色支撐物，最終階段再換成場景實物並保留接觸位置。

## 4. 放置相機

[`camera.py`](../scripts/character_image/camera.py) 的 `resolve_camera` 合併預設值、姿勢預設的相機與明確覆寫值。有 `distance_cm` 才啟用透視，否則 `render.render_pose` 保持正交投影。CLI 的 `distance`、`lens` 對應 `distance_cm`、`lens_mm`。目標點可選取樣頭部中心、胸口環中心或骨盆。

| 參數 | 意義 | 有效範圍／預設 |
|---|---|---|
| `yaw` | 繞目標旋轉 | -180°～180°；沿用姿勢預設或 0° |
| `pitch` | 正值往下看 | -85°～85°；沿用姿勢預設或 0° |
| `roll` | 旋轉畫面右方與上方軸線 | -45°～45°；0° |
| `distance_cm` | 相機到目標的距離 | 40～2000 公分；預設不提供 |
| `lens_mm` | 35 mm 等效焦段 | 14～200 mm；35 mm |
| `target` | 瞄準點 | `head`、`chest`、`pelvis`；`chest` |

玩家模式提供眼高與水平距離：站立 160／100 公分、坐著 115／100、跪著 80／90、趴地 20／75。可用 `--eye-height`、`--viewer-distance`、`--viewer-yaw` 覆寫。目標高度為 `t`、眼高為 `h`、水平距離為 `d` 時，pitch 是 `atan2(h−t, d)`，相機到目標距離是 `hypot(d, h−t)`。玩家模式預設 24 mm；此時 `--camera` 明確指定 yaw、pitch 或 distance 會衝突，只能補 lens、roll、target。

`resolve_camera` 玩家模式原始碼節錄：

```python
        height, horizontal, _ = VIEWERS[viewer]
        horizontal = horizontal if viewer_distance is None else viewer_distance
        height = height if eye_height is None else eye_height
        if not math.isfinite(horizontal) or horizontal <= 0: raise ValueError('--viewer-distance must be finite and positive')
        if not math.isfinite(height) or height < 0: raise ValueError('--eye-height must be finite and non-negative')
        parts, _, info = pose_scene(pose, spec)
        target = camera_targets(parts, info)[resolved['target']]
        delta = height-target[1]
        resolved.update(yaw=pose['camera']['yaw'] if viewer_yaw is None else viewer_yaw,
            pitch=math.degrees(math.atan2(delta, horizontal)), distance_cm=math.hypot(horizontal, delta),
            lens_mm=overrides.get('lens_mm', 24))
    return validate_camera(resolved)
```

`camera_basis` 回傳右方、上方、前方三個單位向量。roll 混合右方與上方，不改前方。`render_perspective` 將相機放在 `target − forward × distance_cm`，再與這三軸做內積，把世界點轉成相機座標；相機前方的 z 為正。

座標基底原始碼節錄：

```python
def camera_basis(camera):
    yaw, pitch, roll = (math.radians(camera[k]) for k in ('yaw', 'pitch', 'roll'))
    right = (math.cos(yaw), 0, math.sin(yaw))
    up = (math.sin(pitch)*math.sin(yaw), math.cos(pitch), -math.sin(pitch)*math.cos(yaw))
    forward = (math.sin(yaw)*math.cos(pitch), -math.sin(pitch), -math.cos(yaw)*math.cos(pitch))
    return (add(mul(right, math.cos(roll)), mul(up, math.sin(roll))),
        add(mul(right, -math.sin(roll)), mul(up, math.cos(roll))), forward)
```

這個姿勢的胸口目標高度為 y=119.780 公分。固定 yaw 15°、roll 0° 時，圖中三個機位為：

| 相機 | Pitch | 距離（公分） | 離地眼高（公分） |
|---|---:|---:|---:|
| A | 8° | 230 | 151.790 ≈ 152 |
| B | 75° | 190 | 303.306 ≈ 303 |
| C | -50° | 150 | 4.873 ≈ 5 |

![瞄準同一胸口目標的三個相機位置](images/3d-cameras.jpg)

## 5. 投影與光柵化

[`render.py`](../scripts/character_image/render.py) 的 `render_perspective` 用 `x′ = f × x / z`、`y′ = f × y / z` 投影相機座標。metadata 使用 24 mm 感光元件高度，垂直視角為 `2 × atan(12/f)`。10 公分近裁切面（`camera.NEAR_CM`）避免幾何穿過相機。單張草圖會在身體幾何保守最小深度小於等於 10 公分時拒絕，並回報可行距離；`sketches.make_pose_views` 則每次後退 10 公分。`mesh.clip_depth` 會把網格三角形，包括支撐物，裁切到近裁切面之外。

肢體鏈的根節點比骨盆遠超過 2 公分時，整條鏈改用較深的 `FAR_CLAY`／`FAR_SUIT`。這是深度提示，沒有模擬打光。

近裁切檢查、投影與遠側判斷原始碼節錄：

```python
    minimum = min(view(p)[2]-radius for part in parts for p, radius in part['balls'])
    required = max(40, (math.floor((camera['distance_cm']+NEAR_CM-minimum)*10)+1)/10)
    if minimum <= NEAR_CM:
        raise ValueError(f'Body crosses the {NEAR_CM} cm near clip; minimum workable distance_cm is {required:g} cm')
    focal = camera['lens_mm']
    def project(p): return (focal*p[0]/p[2], focal*p[1]/p[2])
    pelvis_depth = view(info['pelvis'])[2]
    far = {k for k, p in info['roots'].items() if view(p)[2] > pelvis_depth+2}
    colors = {('limb', False): CLAY, ('limb', True): FAR_CLAY, ('shorts', False): SUIT, ('shorts', True): FAR_SUIT}
```

人物投影範圍會縮放到畫布寬高的 84% 內，支撐物不參與這個範圍。自動縮放會抵消只換焦段造成的尺寸變化，所以成圖輪廓的透視強弱要靠距離調整，不能只換焦段。畫面 y 軸會反向以配合 Pillow，頂點另附深度倒數 `1/z` 交給光柵器。

畫布縮放與 2 倍超取樣原始碼節錄：

```python
    xs, ys = [p[0] for p in bounds], [p[1] for p in bounds]
    w, h = POSE_ASPECTS[pose['aspect']]
    scale = min(w*.84/(max(xs)-min(xs)), h*.84/(max(ys)-min(ys)))
    ox = (w-(max(xs)-min(xs))*scale)/2-min(xs)*scale
    oy = (h-(max(ys)-min(ys))*scale)/2+max(ys)*scale
    def screen(p): return ox+p[0]*scale, oy-p[1]*scale
    surfaces = [([(*(v*2 for v in screen(p)), p[2]) for p in points], faces, fill) for points, faces, fill in meshes]
    layer = raster_surfaces(surfaces, w*2, h*2).resize((w, h), Image.Resampling.LANCZOS)
    canvas = Image.new('RGB', (w, h), 'white')
    canvas.paste(layer, (0, 0), layer.getchannel('A'))
```

[`mesh.py`](../scripts/character_image/mesh.py) 的 `raster_surfaces` 以像素中心逐列掃描三角形，沿掃描線內插深度倒數，z-buffer 只留下較大的值，也就是較近的表面。小容差讓重疊表面保持穩定。表面標籤決定單色填色與邊線。光柵化先用輸出寬高各兩倍的尺寸執行，再透過 Pillow 的 Lanczos 縮圖平滑邊緣。

深度比較原始碼節錄：

```python
                if len(ends) != 2: continue
                (left, z0), (right, z1) = sorted(ends)
                if right-left < 1e-9: continue
                start, stop = max(0, math.ceil(left-.5)), min(width, math.ceil(right-.5))
                dz = (z1-z0)/(right-left)
                z = z0+(start+.5-left)*dz
                for index in range(y*width+start, y*width+stop):
                    if z > depths[index]*(1+1e-5)+1e-10: depths[index], labels[index] = z, label
                    z += dz
```

![以深淺區分近側與遠側肢體的透視草圖](images/3d-shaded.jpg)

## 6. 把量測轉成文字

`render.render_perspective` 負責幾何量測，再由 [`describe.py`](../scripts/character_image/describe.py) 的 `camera_description`、`foot_description`、`pose_description` 轉成繁體中文提示。文字讓影像模型理解縮短效果，幾何姿勢本身不會跟著改變。

| 量測 | 規則與文字用途 |
|---|---|
| 臉部朝向與頭到相機向量的夾角 | `<70°` 為 `visible`；`70° ≤ angle <115°` 為 `profile`；`≥115°` 為 `hidden`。側臉與隱藏規則避免最終提示硬要求正面且清楚可見的臉。 |
| 骨盆到頸部軸線與軀幹到相機向量的夾角 | `≤40°` 描述強烈俯拍縮短，但不彎腰前傾；`>140°` 描述腳近頭遠，但不後仰。剛好 140° 不會進入第二個分支。 |
| 世界座標中的臉部仰角 | 臉沒有隱藏且偏離相機至少 30° 時，用 `atan2(face_y, hypot(face_x, face_z))` 算相對世界地板的仰角。絕對值 `<12°` 寫保持水平，否則寫抬頭／低頭角度。 |
| 畫面上的視線方向 | 正規化後的相機水平分量超過 ±0.35 才加左／右，計算包含相機 roll。頭部俯仰不用畫面上／下或斜向詞，視線跟隨頭部而非看鏡頭。 |
| 肩根與髖根的投影 | 右減左的 x 間距除以人物投影寬度。兩組皆 `≥0.04`，本人右肢在畫面右側；皆 `≤−0.04` 則在畫面左側。兩組不同向或重疊時省略。 |

`camera_description` 世界仰角與畫面左右原始碼節錄：

```python
    if face != 'hidden' and measurements.get('face_angle_deg', 0) >= 30:
        elevation = measurements['face_elevation_deg']
        tilt = '頭部保持水平、平視前方，不抬頭也不低頭' if abs(elevation) < 12 else f'頭部{"抬起" if elevation >= 12 else "低下"}約 {max(1, round(abs(elevation)))}°'
        direction = measurements['face_direction_camera']
        horizontal = math.sqrt(dot(direction, direction))*math.cos(math.radians(elevation))
        x = round(direction[0]/horizontal, 12) if horizontal > 1e-9 else 0
        side_text = '，臉偏向畫面右側' if x > .35 else '，臉偏向畫面左側' if x < -.35 else ''
        text += f'；{tilt}{side_text}，視線跟隨頭部方向，不看鏡頭'
    gaps = list(measurements.get('limb_screen_gaps', {}).values())
    limb_side = '右' if len(gaps) == 2 and min(gaps) >= .04 else '左' if len(gaps) == 2 and max(gaps) <= -.04 else ''
    if limb_side:
        text += f'；畫面左右：她的右手、右腳在畫面{limb_side}側，左手、左腳在畫面{"左" if limb_side == "右" else "右"}側，描述中的左右都是指她自己的左右'
```

`skeleton.foot_measurements` 量測腳跟球與腳尖球底部離地高度，最低取 0。以 1.5 公分為容差：兩端皆小於等於容差是 `flat`，只有腳跟是 `heel`，只有腳尖是 `toe`，皆不是則是 `off`。腳距使用兩腳踝的水平距離。只有一隻腳是 flat 時，才標示承重腳。

腳部量測原始碼節錄：

```python
def foot_measurements(info):
    feet, forward = {}, info['pelvis_forward']
    for side, sign in SIDES:
        foot = info['foot_geometry'][side]
        heel, toe = (max(0, foot[end][0][1]-foot[end][1]) for end in ('heel', 'toe'))
        direction = add(foot['toe'][0], mul(foot['heel'][0], -1))
        angle = math.degrees(math.atan2(forward[2]*direction[0]-forward[0]*direction[2],
            forward[0]*direction[0]+forward[2]*direction[2])) if math.hypot(*forward[::2])*math.hypot(*direction[::2]) > 1e-8 else 0
        feet[side] = {'state': ('flat' if toe <= 1.5 else 'heel') if heel <= 1.5 else ('toe' if toe <= 1.5 else 'off'),
            'heel_cm': heel, 'toe_cm': toe, 'toe_out_deg': sign*angle, 'sole_down': -foot['sole_normal'][1]}
    ankles = [info['foot_geometry'][side]['ankle'] for side, _ in SIDES]
    feet['stance_cm'] = math.hypot(ankles[0][0]-ankles[1][0], ankles[0][2]-ankles[1][2])
    flat = [side for side, _ in SIDES if feet[side]['state'] == 'flat']
    feet['weight'] = flat[0] if len(flat) == 1 else None
```

`describe.foot_description` 在非腳部身體表面小於等於離地 3 公分、且 `airborne_cm` 為 0 時省略整句，涵蓋跪姿、坐地、躺姿與手撐地。此檢查排除道具與支撐物。已接地腳的腳底朝下分量小於 0.5 時，省略該腳個別描述，避免把腳側／腳背接地寫成正常腳底接地。只有接地腳且內外轉絕對角度至少 20° 才寫腳尖方向。雙腳離地改述最低離地高度。透視 pitch 絕對值至少 30° 時，加上以著地文字與腳距為準的提醒。這些都是幾何判斷，沒有計算壓力或物理平衡。

`camera.camera_differs` 判斷是否使用玩家模式、環繞 yaw 差超過 30°，或 pitch 差超過 20°。符合時，主姿勢提示會用 `pose_description(..., filter_camera=True)`：依中文逗號、分號、句號拆句，省略包含「鏡頭」的子句。後面追加的姿勢真值一律使用這個過濾版本，避免舊預設機位蓋過新視角。

## 7. 把光源與影子固定在世界座標

像把一盞燈固定在屋頂，相機繞人走時不搬動燈。以 2026-12-11 的 `stand-hand-hip` 12 視角測試為例，每張都用 `--light yaw=60,elevation=10`：相機 yaw 60 看到順光，yaw 15 的光在相機左後方、影子往遠離鏡頭且偏畫面右側延伸，yaw −120 則朝向光源。同一場景只有一個太陽。

`camera.parse_light` 要求 yaw（−180～180°）與 elevation（1～90°）都必填，沿用 `parse_camera` 的鍵值與數值錯誤格式。光源的 yaw 指向相同 yaw 相機所在的世界方向，不隨目前機位旋轉。只有透視草圖與 `pose-views` 接受光源設定；未指定時不增加 metadata，也不改提示。

`render.render_perspective` 把朝向光源的世界向量轉到相機右、上、前軸。前向分量為正時，沿用人物的 `project` 與 `screen`，將光源視為無限遠點投影；`in_frame` 檢查實際自動取景後的畫布，最終圖也保留此構圖。影子從骨盆正下方的地板起算，沿光源水平方向的反向走 40 公分，若跨過近裁切面就縮短。投影向量決定畫面左右；與正規化後的相機水平觀看方向做內積，決定朝向或遠離鏡頭。影長除以站立身高為 `1/tan(elevation)`。

`render_perspective` 的量測與 metadata 原始程式碼：

```python
    if light is not None:
        yaw, elevation = math.radians(light['yaw']), math.radians(light['elevation'])
        direction = (-math.sin(yaw)*math.cos(elevation), math.sin(elevation), math.cos(yaw)*math.cos(elevation))
        light_camera = [dot(direction, axis) for axis in (right, up, forward)]
        position = screen(project(light_camera)) if light_camera[2] > 0 else None
        shadow = (math.sin(yaw), 0, -math.cos(yaw))
        start = view((info['pelvis'][0], 0, info['pelvis'][2]))
        step = [dot(shadow, axis) for axis in (right, up, forward)]
        distance = min(40, max(0, (start[2]-NEAR_CM)/-step[2])) if step[2] < 0 else 40
        end = add(start, mul(step, distance))
        a, b = screen(project(start)), screen(project(end))
        horizontal = (forward[0], 0, forward[2])
        measurements['light'] = {'relative_yaw_deg': (light['yaw']-camera['yaw']+180)%360-180,
            'light_camera': light_camera, 'in_frame': position is not None and 0 <= position[0] < w and 0 <= position[1] < h,
            'screen_px': position, 'shadow': {'screen_vector_px': [b[0]-a[0], b[1]-a[1]],
                'away_from_camera': dot(shadow, horizontal)/math.hypot(horizontal[0], horizontal[2]),
                'length_ratio': 1/math.tan(elevation)}}
        extra.update(light=light, light_text=light_description(light, measurements['light'], w))
```

`describe.light_description` 依相對 yaw 絕對值的 30°、75°、105°、150° 門檻，分成順光、側順光、側光、側逆光、逆光。相機右與前分量決定光源位置；以水平長度的四分之一區分正向、斜向與側向，也省略過弱的受光側判斷。入鏡光源依畫布寬度三等分描述左右或中間。影子的深度分量與正規化後畫面水平分量使用 0.38 門檻，不寫畫面上下。影長取最接近的 0.5 倍身高，最小 0.5 倍；超過 4 倍寫很長，仰角 ≥60° 改寫很短。每句最後固定要求接觸陰影，並以光線文字覆蓋白模的攝影棚示意影子。

`describe.py` 的文字函式原始程式碼：

```python
def light_description(light, measurements, width):
    angle = abs(measurements['relative_yaw_deg'])
    kind = '順光' if angle <= 30 else '側順光' if angle <= 75 else '側光' if angle <= 105 else '側逆光' if angle <= 150 else '逆光'
    right, _, forward = measurements['light_camera']
    horizontal = math.hypot(right, forward)
    side = '左' if right < 0 else '右'
    where = (side if abs(right) >= horizontal*.25 else '正')+('前方' if forward > 0 else '後方')
    if abs(forward) < horizontal*.25: where = side+'側'
    clauses = [f'主光源（例如太陽）高度約 {light["elevation"]:g}°，在相機{where}，屬於{kind}']
    if measurements['in_frame']:
        x = measurements['screen_px'][0]
        position = '左側' if x < width/3 else '右側' if x >= width*2/3 else '中間'
        clauses.append(f'光源出現在畫面{position}的遠處，人物背光，輪廓有邊緣光')
    else: clauses.append('光源不在畫面內，不要把太陽或光源畫進畫面')
    if kind == '順光': clauses.append('人物正面受光')
    elif kind == '逆光': clauses.append('人物大部分在背光陰影中')
    elif abs(right) >= horizontal*.25: clauses.append(f'人物朝畫面{side}側的一面受光，另一側較暗')
    shadow = measurements['shadow']
    depth = '往遠離鏡頭的方向' if shadow['away_from_camera'] > .38 else '朝鏡頭方向' if shadow['away_from_camera'] < -.38 else ''
    dx, dy = shadow['screen_vector_px']
    screen_side = '畫面'+('右側' if dx > 0 else '左側') if abs(dx) > math.hypot(dx, dy)*.38 else ''
    direction = depth+('、偏'+screen_side if depth and screen_side else '往'+screen_side if screen_side else '')
    if direction: clauses.append('影子從腳下'+direction+'延伸'+('，大半被人物擋住' if kind == '順光' else ''))
    ratio = shadow['length_ratio']
    clauses.append('影子很短，集中在腳下' if light['elevation'] >= 60 else
        ('影子很長，' if ratio > 4 else '')+f'長度約身高的 {max(.5, math.floor(ratio*2+.5)/2):g} 倍')
    clauses.extend(('腳與地面接觸處要有接觸陰影', '圖 1 白模的地面陰影只是攝影棚示意，光線與影子方向以這段描述為準'))
    return '光線：'+'；'.join(clauses)+'。'
```

只有最終階段搭配 `--camera-sketch` 時，才把這段文字接在 `camera_text` 後，並在 `job.camera` 保存 `light`／`light_text`。姿態與融合階段維持純白攝影棚；即使提供光源 metadata，草圖像素也不改變。

## 8. 影像模型實際收到什麼

[`sketches.py`](../scripts/character_image/sketches.py) 的 `make_pose_sketch` 寫出乾淨 PNG、JSON metadata，透視時再產生同方向姿勢參考圖。`make_pose_reference` 使用相同姿勢與身材、目標 yaw、姿勢預設的 pitch、零 roll 與正交投影。所以這張「平視」參考不會強制 pitch 為 0。選用格線 PNG 只供人工檢查。

草圖與參考圖建立原始碼節錄：

```python
    camera = resolve_camera(pose, s, camera, viewer, viewer_distance, viewer_yaw, eye_height)
    reference_path = out.with_name(out.stem+'-pose-ref.png') if 'distance_cm' in camera and not pose_reference else None
    outputs = [out, meta]+([grid_path] if grid else [])+([reference_path] if reference_path else [])
    if any(p.exists() or p.is_symlink() for p in outputs): raise FileExistsError(f'Output or metadata exists: {out}')
    image, info = render_pose(pose, s, camera, viewer, grid, light)
    out.parent.mkdir(parents=True, exist_ok=True)
    created = []
    try:
        with out.open('xb') as f:
            created.append(out)
            image.save(f, format='PNG')
        extra = {k: v for k, v in info.items() if k not in ('grid_image', 'pelvis', 'roots', 'foot_geometry', 'pelvis_forward', 'ground_cm', 'seat_height_cm', 'scale_px_per_cm', 'figure_box_px')}
        if reference_path:
            pose_reference = make_pose_reference(pose, s, reference_path, camera['yaw'])
```

[`jobs.py`](../scripts/character_image/jobs.py) 的 `prepare` 先核對預設 ID 與草圖 SHA-256，再驗證姿勢參考圖的 PNG 格式與雜湊，最後附加到參考圖清單。

| 階段 | 參考圖順序 |
|---|---|
| `pose` | 圖 1：乾淨透視草圖；圖 2：同方向正交姿勢參考圖 |
| `fuse` | 圖 1：生成的姿態卡；圖 2：身材卡；圖 3：姿勢參考圖 |
| `final` | 圖 1：融合卡，或已符合目標體型的姿態卡；圖 2：服裝卡；圖 3：人臉卡；圖 4：姿勢參考圖 |

融合與最終階段用 `--camera-sketch` 指向原始草圖，搭配同一個 `--pose-preset`。草圖提供 metadata，不會再加成一張參考圖。各階段的圖 1 決定機位與透視；姿勢參考圖只核對動作、重心、頭部角度與左右肢體。

進入透視分支後，提示組裝原始碼節錄：

```python
        if 'pose_reference' in sketch:
            reference=sketch['pose_reference']
            if not isinstance(reference,dict) or not {'path','sha256'}<=reference.keys():
                raise ValueError('Invalid pose_reference; redraw it with pose-sketch')
            image=inspect_image(reference['path'])
            if image['format']!='PNG': raise ValueError('Pose reference must be a PNG')
            if image['sha256']!=reference['sha256']: raise ValueError('Pose reference changed since it was drawn; redraw it with pose-sketch')
            images.append({'index':len(images)+1,'role':'pose_reference_view',**image})
            prompt += f'\n圖 {len(images)} 是同一姿勢、同一方向但不加透視的平視參考圖，只用來核對姿勢、重心、頭部角度與左右手腳的位置，不決定機位、服裝或臉部；機位與透視以圖 1 為準。'
            prompt += '\n姿勢真值：'+pose_description(pose,True)
            if sketch.get('foot_text'): prompt += '\n'+sketch['foot_text']
        prompt += '\n'+sketch['camera_text']
        if stage=='final' and sketch.get('light_text'): prompt += '\n'+sketch['light_text']
```

追加順序是參考圖說明 → 過濾後的姿勢真值 → 腳的位置（有內容時）→ 相機文字 → 光線文字（僅最終階段，存在時加入）。舊版透視 metadata 若沒有姿勢參考圖，不會追加姿勢真值與腳部區塊。job 保存解析後的相機、原始草圖、文字與追加參考圖；`render` 依順序送出圖片，以及準備好的提示詞與畫幅。草圖不提供臉或衣服身分，最終階段由獨立資產卡補上。

## 同一個姿勢，只移動相機

改變 yaw 或 pitch 時，場景幾何與關節角度保持固定，因此能區分機位變化與換姿勢。生成的灰模姿態卡與成圖，仍可能偏離這份固定幾何。

![相機環繞同一個姿勢的結果](images/3d-orbit.jpg)

## 多人同場

`group.render_group` 用 `pose_scene` 建出每個人，以骨盆為中心用 `ry(turn)` 轉身，再移到 `(x, y, z)`，`y` 是台階高度。所有人共用一台相機，鏡頭對準各人目標點的平均位置；表面也共用同一個深度緩衝，前後遮擋因此正確。`--shot medium` 和 `--shot close` 只用每個人大腿中段或胸口以上的點決定取景，其餘部分從畫面下緣裁掉。影像模型容易把四分之三側臉畫成正側面，所以 `group.face_direction` 會把量到的頭部方向寫成一句話。頭被擋住時會拒絕草圖，`head_visibility` 在每顆頭上取樣，檢查是不是本人的代表色。部位超過 255 個時，`merge_meshes` 會合併同一肢體的部位，因為光柵化最多支援 255 個標籤。

## 實跑學到的問題與修正

| 觀察到的問題 | 流程中的修正或緩解方式 |
|---|---|
| 超過約 60° 的 pitch 容易被模型拉平 | 每階段帶入相機文字與原始草圖 metadata，逐張比對草圖；需要穩定結果時，盡量使用絕對 pitch 約 60° 以內。文字不能保證極端機位。 |
| 畫面上／下的視線詞讓模型抬頭或低頭 | 改用世界座標仰角描述頭部俯仰，畫面方向只寫左／右，並要求視線跟隨頭部。 |
| 正面參考讓背面視角的左右手腳被對調 | 每個不同 yaw 產生同方向正交參考，根節點投影足夠分離時，再加上量測得出的畫面左右肢體說明。 |
| 極端機位把腳藏起來或畫得很大 | 加入幾何算出的著地方式、腳跟高度與腳踝間距，絕對 pitch ≥30° 再加提醒。 |
| 每個視角都在人物背後各放了一顆太陽 | 把同一光源固定在世界座標，依機位計算光源入鏡、受光面與影子方向，只在最終階段帶入光線文字。 |

[12 視角範例](../README.zh-TW.md#範例同一個姿勢的-12-個視角) 保留了尚未解決的偏移：要求 pitch 75° 的成圖看起來約 55°，灰模稍微彎腰，-50° 灰模則有一點抬頭。粗跟短靴也讓抬起的腳跟不明顯。這些是視覺觀察，沒有反解相機參數，也不代表上述修正能消除所有偏移。

## 限制

幾何模型沒有手指、頭髮、衣服或肌肉。灰色上衣與短褲的顏色只是部位標記，沒有布料模擬。腳跟與腳尖形狀只有兩顆球，再接到腳踝，因此鞋型與腳趾細節仍要靠提示詞與資產卡。沒有碰撞檢查、逆向運動學接觸約束或平衡模擬。預設姿勢是手動調整，所有參數範圍都是示意驗證界線，不保證符合解剖限制。

## 要改哪裡

- **新增關節參數：** 在 `common.POSE_RANGES` 定義範圍，再於 `skeleton.pose_scene` 與相關座標組合套用，更新受影響的 `references/poses/*.json`。`poses.validate_pose` 已會將 arm／leg 群組套到左右兩側。用 `PosePresetTests.test_invalid_presets` 檢查省略值與非法值，再畫過全部預設，檢查接地與方向。
- **新增相機預設：** 在 `camera.POSE_VIEWS` 加入命名視角，或在姿勢 JSON 設定選用相機欄位。`sketches.make_pose_views` 的命名 yaw 是相對姿勢預設 yaw，地板視角調整與近裁切後退也在這裡。更新 `PerspectiveCameraTests.test_pose_views_files_sheet_and_no_overwrite`、`test_pose_views_steps_out_for_near_clip`、`test_cli_camera_viewer_prepare_and_views`；視角數變動時，一起更新寫明四個視角的文件。
- **新增文字子句：** 在 `render.render_perspective` 或 `skeleton.foot_measurements` 計算需要的量測，再由 `describe.py` 組字。若要改提示插入位置，也要檢查 `jobs.prepare`。更新對應的 `FootPositionTests` 或 `PerspectiveCameraTests` 邊界測試；提示順序或傳遞方式改變時，也更新 `test_foot_metadata_and_prepare_order_for_both_projections` 與 `test_prepare_fuse_final_camera_sketch`。

這些測試類別位於 [`tests/test_character_assets.py`](../tests/test_character_assets.py)；固定光源由 [`tests/test_light.py`](../tests/test_light.py) 的 `FixedLightTests` 驗證。從 repo 根目錄執行離線測試：

```bash
.venv/bin/python -m unittest discover -s tests -q
```
