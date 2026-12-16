# Bản đồ quy trình dịch game – GameVietsub

> **Dành cho AI / người phát triển tiếp theo.** Đọc hết tài liệu này trước khi sửa bất cứ phần nào liên quan tới
> quét, dịch hay ghi bản dịch vào game. Mọi bước phải tuân theo **Mục 1 – Quy tắc bắt buộc**. Khi thêm hỗ trợ cho
> một loại game mới, làm đúng **Mục 7 – Quy trình thêm định dạng mới** và **Mục 9 – Các mức kiểm chứng**.
>
> Cập nhật lần cuối: 12/2026. Khi thay đổi quy trình, cập nhật luôn tài liệu này (sơ đồ + bảng trạng thái).

---

## Mục lục

1. [Quy tắc bắt buộc](#1-quy-tắc-bắt-buộc)
2. [Sơ đồ tổng thể](#2-sơ-đồ-tổng-thể)
3. [Bản đồ mã nguồn](#3-bản-đồ-mã-nguồn)
4. [Bước 1 – Nhận diện engine](#4-bước-1--nhận-diện-engine)
5. [Bước 2 – Trích chữ](#5-bước-2--trích-chữ)
6. [Bước 3 → 6 – Lập kế hoạch, ước tính, dịch, ghi](#6-bước-3--6--lập-kế-hoạch-ước-tính-dịch-ghi)
7. [Quy trình thêm định dạng mới](#7-quy-trình-thêm-định-dạng-mới)
8. [Font tiếng Việt](#8-font-tiếng-việt)
9. [Các mức kiểm chứng](#9-các-mức-kiểm-chứng)
10. [Bảng trạng thái theo engine](#10-bảng-trạng-thái-theo-engine)
11. [Việc còn lại](#11-việc-còn-lại)
12. [Lệnh hay dùng](#12-lệnh-hay-dùng)

---

## 1. Quy tắc bắt buộc

| # | Quy tắc | Vì sao |
|---|---------|--------|
| 1 | **Không sửa file game thật khi thử nghiệm.** Quét chỉ đọc; thử ghi trên bản sao trong thư mục tạm. Chỉ ghi vào game thật khi người dùng yêu cầu rõ ("thử ghi trong game"). | File game hỏng thì người dùng phải tải lại game. |
| 2 | **Luôn sao lưu trước khi ghi** (`BackupManager.backup()` trước `handler.write()`), trừ khi bản dịch nằm trong gói/mod riêng không đè file gốc. | Để "Khôi phục" đưa game về nguyên bản. |
| 3 | **Ưu tiên cách ghi không đụng file gốc**: gói vá `.pak` ưu tiên cao, mod, Resource Pack, gói Content Patcher, plugin runtime. | Xóa một thư mục là gỡ xong; game cập nhật không phá bản dịch. |
| 4 | **Không gọi API trả tiền** (Claude) nếu chưa hiện ước tính chi phí và người dùng chưa đồng ý. Khi thử nghiệm dùng **bản dịch giả** (ví dụ thêm "Việt " vào đầu câu). | Tiền của người dùng. |
| 5 | **Không đọc / ghi / commit khóa API, file `.env`**; không yêu cầu người dùng dán khóa vào chat. | Bảo mật. |
| 6 | **Không động vào mod Việt hóa người dùng đã cài** (ví dụ mod Việt hóa Stardew, Silksong, Sekiro): chỉ đọc để học cách làm. | Không phá công sức người khác / thiết lập của người dùng. |
| 7 | **Game có chống gian lận** (EasyAntiCheat, BattlEye): cảnh báo, chỉ dùng cho chơi đơn. Chế độ runtime chỉ cho game offline. | Tránh bị khóa tài khoản. |
| 8 | **Test không gọi mạng**, không cần game thật (test dùng game thật phải `skipif` khi máy không có game). | CI/máy khác vẫn chạy được. |
| 9 | **Không chạy file .exe tải về**, chỉ phân tích tĩnh. Tải gì cũng phải hỏi người dùng trước. | An toàn máy người dùng. |
| 10 | **Không giả kết quả.** Chưa thử trong game thì nói "chưa kiểm chứng trong game"; nêu rõ mức kiểm chứng (Mục 9). | Người dùng quyết định dựa trên báo cáo. |
| 11 | Commit bằng danh tính trong repo (Bin2411 / email noreply). **Chỉ push khi người dùng nói "Đẩy lên GitHub".** | Quy ước của dự án. |
| 12 | Trả lời người dùng bằng **tiếng Việt**. | Người dùng là người Việt. |

---

## 2. Sơ đồ tổng thể

```mermaid
flowchart TD
    A["Thư viện Steam<br/>steam.py"] --> B["Bước 1: Nhận diện engine<br/>detect.detect(root)"]
    B --> C{"Có đích đọc được?<br/>info.targets"}
    C -- "Không" --> C1["Báo cảnh báo<br/>info.warnings<br/>(engine chưa hỗ trợ / mã hóa)"]
    C -- "Có" --> D["Bước 2: Trích chữ<br/>pipeline.extract_all()<br/>handler.extract() -> TextUnit"]
    D --> E["Gắn bản Việt hóa chính thức có sẵn<br/>_attach_official()"]
    E --> F["Bước 3: Lập kế hoạch<br/>Pipeline.plan()"]
    F --> F1["Gộp trùng theo nội dung"]
    F1 --> F2["Bản chính thức -> Bộ nhớ dịch (TM)<br/>-> Từ điển câu phổ biến -> Giữ tên riêng"]
    F2 --> F3["Gộp chuỗi chỉ khác con số<br/>bảo vệ biến/thẻ bằng ⟦n⟧"]
    F3 --> F4["Chia lô theo loại short/long"]
    F4 --> G["Bước 4: Ước tính chi phí<br/>Estimate"]
    G --> H{"Người dùng đồng ý?"}
    H -- "Không" --> Z["Dừng, không tốn tiền"]
    H -- "Có" --> I["Bước 5: Dịch<br/>Pipeline.translate()<br/>realtime hoặc Batch API, trần ngân sách"]
    I --> I1["Kiểm tra ký hiệu ⟦n⟧<br/>placeholders.restore()"]
    I1 -- "Sai" --> I2["Thử lại theo lô nhỏ"]
    I1 -- "Đúng" --> I3["Lưu vào bộ nhớ dịch tm.put()"]
    I2 --> I3
    I3 --> J{"Chế độ ghi"}
    J -- "Sửa file / tạo gói" --> K["Bước 6: Ghi<br/>Pipeline.apply()<br/>sao lưu -> handler.write()"]
    J -- "Không sửa file game<br/>(Unity offline)" --> K2["apply_runtime()<br/>BepInEx + XUnity"]
    K --> L["Font tiếng Việt<br/>kiểm tra / thay / tự tạo"]
    K2 --> L
    L --> M["Người chơi mở game kiểm tra"]
    M -- "Lỗi" --> N["Khôi phục<br/>Pipeline.restore()"]
```

**Đơn vị dữ liệu chính**

```mermaid
classDiagram
    class EngineInfo {
        engine: str
        root: Path
        targets: list~Target~
        notes: list~str~
        warnings: list~str~
        fonts: list~Path~
        paks: list~Path~
        flags: set~str~
    }
    class Target {
        path: Path  "file sẽ bị ghi (hoặc file đích của gói)"
        handler: Handler
    }
    class Handler {
        name: str
        extract(path) list~TextUnit~
        write(path, units, translations) bool
    }
    class TextUnit {
        file: Path
        key: str  "vị trí chuỗi, handler tự hiểu"
        source: str
        kind: short|long|auto
        context: str
        meta: dict
    }
    EngineInfo "1" --> "*" Target
    Target --> Handler
    Handler ..> TextUnit : tạo ra
```

---

## 3. Bản đồ mã nguồn

| Nhóm | File | Vai trò |
|------|------|---------|
| Điều phối | `vietsub/pipeline.py` | `extract_all`, `Pipeline.scan/plan/translate/apply/apply_runtime/restore` |
| Nhận diện | `vietsub/detect.py` | `detect(root) -> EngineInfo` (chọn handler theo engine) |
| Dịch | `vietsub/translator.py` | Prompt hệ thống (`build_system_prompt`), gọi Claude, Batch API |
| | `vietsub/placeholders.py` | Bảo vệ biến/thẻ thành `⟦n⟧`, khôi phục và kiểm tra |
| | `vietsub/optimize.py` | Lọc tiếng Anh (`looks_english`), tên riêng, gộp chuỗi chỉ khác số |
| | `vietsub/common_phrases.py` | Từ điển câu phổ biến (miễn phí) |
| | `vietsub/tm.py` | Bộ nhớ dịch (dịch rồi không trả tiền lại) |
| | `vietsub/cost.py` | Ước tính token / chi phí, `Budget` (trần tiền) |
| Ghi / an toàn | `vietsub/backup.py` | Sao lưu, khôi phục, áp lại bản dịch |
| | `vietsub/runtime.py` | Chế độ không sửa file game (BepInEx + XUnity) |
| | `vietsub/fonts.py` | Kiểm tra / thay font TTF/OTF |
| | `vietsub/safety.py` | Kiểm tra link/file Việt hóa tải về |
| Định dạng | `vietsub/formats/base.py` | `TextUnit`, `Handler`, `is_translatable`, đọc/ghi giữ mã hóa |
| | `vietsub/formats/generic.py` | JSON, CSV, PO, XML, INI... (file chữ rời) |
| | `formats/renpy.py`, `rpgmaker.py` | Ren'Py, RPG Maker |
| | `formats/unity.py`, `addressables.py` | Unity: TextAsset, I2, bảng dữ liệu, MonoBehaviour, Addressables |
| | `formats/unreal.py`, `ue_pak.py`, `ue_assets.py`, `ue_iostore.py` | Unreal: `.locres`, `.pak`, FText trong asset, IoStore UE5 |
| | `formats/larian.py` | Baldur's Gate 3 / DOS2 (LSPK) |
| | `formats/fromsoft.py` | FromSoftware (chỉ khi đã có Mod Engine) |
| | `formats/godot.py` | Godot `.pck` (`.translation`) |
| | `formats/w3strings.py` | The Witcher 3 |
| | `formats/klei.py` | Don't Starve Together |
| | `formats/dotnet_res.py` | Terraria (JSON nhúng trong .exe) |
| | `formats/xnb.py`, `lzx.py` | Stardew Valley (`.xnb` nén LZX) → gói Content Patcher |
| | `formats/spritefont.py`, `vifont.py`, `xna_fonts.py` | Font ảnh XNA: đọc/ghi, ghép dấu tiếng Việt |
| Giao diện | `gui/app.py` … | PySide6 |
| Test | `tests/` | pytest, không gọi mạng |

---

## 4. Bước 1 – Nhận diện engine

`detect._detect()` kiểm tra **theo đúng thứ tự dưới đây**; nhánh đầu tiên khớp sẽ trả kết quả. Khi thêm engine mới,
đặt nhánh **trước** "Các engine chưa hỗ trợ" và **sau** các nhánh có dấu hiệu chắc chắn hơn.

```mermaid
flowchart TD
    S(["root"]) --> R1{"Ren'Py?<br/>có thư mục renpy/ và game/"}
    R1 -- "có" --> E1["Ren'Py"]
    R1 -- "không" --> R2{"FromSoftware<br/>+ Mod Engine?"}
    R2 -- "có" --> E2["FromSoftware"]
    R2 -- "không" --> R3{"Larian LSPK?<br/>Localization/English.pak"}
    R3 -- "có" --> E3["Larian"]
    R3 -- "không" --> R4{"RPG Maker?<br/>www/data, .rvdata2"}
    R4 -- "có" --> E4["RPG Maker"]
    R4 -- "không" --> R5{"Unity?<br/>*_Data + globalgamemanagers<br/>/ mainData / level0"}
    R5 -- "có" --> E5["Unity"]
    R5 -- "không" --> R6{"RE Engine?<br/>.pak bắt đầu KPKA"}
    R6 -- "có" --> E6["RE Engine: chưa hỗ trợ"]
    R6 -- "không" --> R7{"Unreal?<br/>.pak / .uproject / Engine/Binaries"}
    R7 -- "có" --> E7["Unreal"]
    R7 -- "không" --> R8{"Godot?<br/>.pck / exe kết thúc GDPC"}
    R8 -- "có" --> E8["Godot"]
    R8 -- "không" --> R9{"Witcher 3?<br/>content/content0 + en.w3strings"}
    R9 -- "có" --> E9["REDengine 3"]
    R9 -- "không" --> R10{"DST?<br/>data/databundles/scripts.zip"}
    R10 -- "có" --> E10["Klei"]
    R10 -- "không" --> R11{"Stardew?<br/>xnb.is_stardew(root)"}
    R11 -- "có" --> E11["MonoGame Stardew"]
    R11 -- "không" --> R12{"có Terraria.exe?"}
    R12 -- "có" --> E12["XNA Terraria"]
    R12 -- "không" --> R13{"data.win / .xp3?"}
    R13 -- "có" --> E13["GameMaker / Kirikiri: chưa hỗ trợ"]
    R13 -- "không" --> E14["Không rõ engine:<br/>tìm file chữ rời"]
```

Sau `_detect`, `detect()` thêm cảnh báo nếu có thư mục `EasyAntiCheat` / `BattlEye`.

---

## 5. Bước 2 – Trích chữ

- `extract_all(targets)` gọi `handler.extract(target.path)` cho từng đích; đích lỗi được bỏ qua kèm log, **không dừng
  cả quy trình**.
- **Unity – quy tắc đọc chuỗi thô:** đọc nguồn chuẩn trước (TextAsset, I2, bảng dữ liệu). Chỉ khi nguồn chuẩn có ít hơn
  `RAW_MIN = 500` câu thì mới bật đọc chuỗi thô trong MonoBehaviour (ví dụ Ori). Lý do: Hollow Knight có 520.000 chuỗi
  nội bộ của PlayMaker; dịch vào sẽ làm hỏng game.
- **Lọc**: `is_translatable()` (bỏ chuỗi rỗng / mã / số), `looks_english()` (bỏ tiếng Pháp/Đức/Tây Ban Nha... và
  chữ có dấu Latin), `_CODEY` (bỏ tên kiểu .NET, đường dẫn, định danh), chữ mẫu giao diện (WWWW, XXXX).
- **Khóa `TextUnit.key`** do handler tự đặt và tự hiểu, ví dụ `sheet:{tên}:{cột}:{dòng}`, `raw:{path_id}:{offset}`,
  `ftext|{namespace}|{key}`, `{asset}|{key}|f{cột}q{ngoặc}` (Stardew), `row|{package}|{offset}` (IoStore).
- **Ghi nhận**: handler có thể có thuộc tính `notes` (thông tin hiện cho người dùng) và `terms` (thuật ngữ của bản
  Việt hóa có sẵn để AI dùng lại).

```mermaid
flowchart LR
    T["Target"] --> X["handler.extract()"]
    X --> F1{"is_translatable?"}
    F1 -- "không" --> D1["bỏ"]
    F1 -- "có" --> F2{"tiếng Anh?<br/>looks_english"}
    F2 -- "không" --> D1
    F2 -- "có" --> F3{"mã / tên kỹ thuật?<br/>_CODEY, chữ mẫu"}
    F3 -- "có" --> D1
    F3 -- "không" --> U["TextUnit(file, key, source, context)"]
```

---

## 6. Bước 3 → 6 – Lập kế hoạch, ước tính, dịch, ghi

### 6.1 Lập kế hoạch (`Pipeline.plan`) – thứ tự lấy bản dịch, rẻ nhất trước

```mermaid
flowchart LR
    A["Chuỗi duy nhất<br/>(bỏ khoảng trắng đầu/cuối)"] --> B{"Bản Việt hóa<br/>chính thức?"}
    B -- "có" --> OK["Đã có bản dịch<br/>(miễn phí)"]
    B -- "không" --> C{"Bộ nhớ dịch TM?"}
    C -- "có" --> OK
    C -- "không" --> D{"Từ điển câu phổ biến?"}
    D -- "có" --> OK
    D -- "không" --> E{"Chỉ là tên riêng?<br/>keep_names"}
    E -- "có" --> OK2["Giữ nguyên tiếng Anh"]
    E -- "không" --> F["Gộp chuỗi chỉ khác số<br/>'Level ⟦0⟧'"]
    F --> G["Bảo vệ biến/thẻ ⟦n⟧"]
    G --> H["Chia lô short / long<br/>batch_max_items, batch_max_chars"]
    H --> AI["Gửi AI (tốn tiền)"]
```

Prompt hệ thống (`translator.build_system_prompt`) gồm: tên game, engine, thể loại, mô tả Steam, luật dịch (giữ
`⟦n⟧`, giữ số dòng, xưng hô nhất quán, UI ngắn gọn, giữ tên riêng, thêm từ chỉ loại cho tên lạ), danh sách tên
riêng, thuật ngữ bản chính thức và bảng thuật ngữ của người dùng. **Giữ prompt cố định trong một lần chạy** để prompt
caching có tác dụng.

### 6.2 Ước tính → xin phép → dịch

```mermaid
sequenceDiagram
    participant U as Người dùng
    participant P as Pipeline
    participant T as Translator (Claude)
    participant M as Bộ nhớ dịch
    P->>U: Ước tính: số chuỗi, token, chi phí USD
    U-->>P: Đồng ý (hoặc dừng)
    loop từng lô, trong trần ngân sách
        P->>P: Budget.try_reserve(ước tính x 1,3)
        P->>T: translate(model, system, items)
        T-->>P: bản dịch theo id + chi phí thực
        P->>P: placeholders.restore() kiểm tra ⟦n⟧
        alt đúng
            P->>M: tm.put(nguồn, bản dịch)
        else sai / thiếu
            P->>P: đưa vào danh sách thử lại
        end
        Note over P: hết max_tokens thì chia đôi lô, model từ chối thì giữ bản gốc
    end
    P->>T: thử lại một lần các chuỗi lỗi (lô 10)
    P-->>U: Báo cáo: đã dịch, lỗi, bỏ qua vì hết ngân sách, chi phí
```

### 6.3 Ghi (`Pipeline.apply`)

1. Dựng `mapping: nguồn -> bản dịch` (thêm lại khoảng trắng đầu/cuối; tùy chọn bỏ dấu `strip_diacritics`).
2. Gom `TextUnit` theo file đích; với mỗi file có chuỗi được dịch: `backup.backup(path)` → `handler.write(path,
   units, mapping)` → `backup.record_written(path)`.
3. Đóng gói lại `.pak` nếu đã giải nén bằng repak.
4. Kiểm tra font (`check_fonts`) và báo chữ thiếu dấu.

**Hợp đồng `handler.write(path, units, translations)`**

- `translations` là map **chuỗi gốc → bản dịch** (không phải theo key). Handler tự đọc lại nguồn, thay chuỗi có trong
  map, giữ nguyên phần còn lại.
- Trả `True` nếu đã ghi file, `False` nếu không có gì thay đổi.
- Không được làm mất cấu trúc: ký tự điều khiển, lệnh kịch bản, căn lề 4 byte, độ dài tiền tố, CRC...
- Ghi vào gói/mod riêng thì `path` là file đích của gói (ví dụ `pack.json`, `content.json`, `zz_GameVietsub_P.pak`).

---

## 7. Quy trình thêm định dạng mới

Làm tuần tự; không bỏ bước. Mỗi bước có tiêu chí "xong".

```mermaid
flowchart TD
    A["1. Khảo sát chỉ đọc<br/>tìm file chữ: tên, cỡ, header, nén, mã hóa"] --> B["2. Tham khảo mod cộng đồng<br/>(nếu có) để biết cách game nhận bản dịch"]
    B --> C["3. Viết bộ đọc trong vietsub/formats/<br/>đọc + ghi khứ hồi giống hệt"]
    C --> D["4. Viết Handler<br/>extract(): TextUnit + key ổn định<br/>write(): theo hợp đồng Mục 6.3"]
    D --> E["5. Thêm nhánh vào detect.py<br/>đúng thứ tự, kèm notes/warnings"]
    E --> F["6. Test tests/test_*.py<br/>dữ liệu dựng giả + skipif cho game thật"]
    F --> G["7. Quét chỉ đọc game thật<br/>đếm câu, xem mẫu ngẫu nhiên, lọc rác"]
    G --> H["8. Ghi thử ra thư mục tạm / bản sao"]
    H --> I["9. Ghi bản dịch giả vào game thật<br/>(khi người dùng cho phép)"]
    I --> J["10. Người dùng mở game xác nhận<br/>chữ hiện + dấu đúng + không lỗi"]
    J --> K["11. Cập nhật Mục 10 tài liệu này"]
```

Tiêu chí từng bước:

| Bước | Xong khi |
|------|---------|
| 1 | Biết chữ tiếng Anh nằm ở file nào, định dạng gì, có nén/mã hóa/CRC không. Ghi ra trong docstring của module. |
| 3 | Đọc rồi ghi lại file gốc cho ra **nội dung giống hệt** (hoặc chỉ khác thứ tự không ảnh hưởng). |
| 4 | Key không đổi giữa hai lần quét; chỉ lấy chữ hiển thị (không lấy tên nội bộ, ID, lệnh). |
| 6 | `pytest` xanh, test không cần mạng; test dùng game thật có `skipif`. |
| 7 | Số câu hợp lý; xem ≥ 20 mẫu ngẫu nhiên không có rác (mã, tiếng nước khác, tên nội bộ). |
| 9 | Dùng bản dịch giả: thêm `"Việt "` vào đầu câu **chỉ khi câu bắt đầu bằng chữ cái** (để không phá lệnh như `$q`, `{0}`). |
| 10 | Có ảnh chụp hoặc log từ người dùng. Chỉ khi đó mới ghi "đã kiểm chứng trong game". |

**Bài học đã gặp** (tránh lặp lại):

- Dữ liệu dạng nhiều trường (Stardew `Data/*`) phải dùng **danh sách cột được phép dịch**; dịch cột tên nội bộ làm
  game mất liên kết đồ vật.
- Kịch bản sự kiện: chỉ dịch phần trong ngoặc kép; thay `"` trong bản dịch bằng `'`, thay `/` bằng `-`.
- Unreal: không sửa asset, thêm vào `Game.locres` (v1) trong gói vá; mã băm nguồn = `zlib.crc32` trên UTF-16 đệm 4 byte.
- Unity: đọc chuỗi thô chỉ khi nguồn chuẩn quá ít (xem Mục 5).
- Stardew: game **không đổi thẳng giữa hai ngôn ngữ do mod thêm** – phải chọn English trước.
- Font Terraria lưu không nén: bỏ trang chỉ chứa chữ Hán (217 MB → 17 MB).

---

## 8. Font tiếng Việt

```mermaid
flowchart TD
    A["Sau khi ghi bản dịch"] --> B{"Loại font của game"}
    B -- "TTF/OTF rời<br/>hoặc font trong Unity .assets" --> C["fonts.check_font_file()<br/>thiếu chữ -> gợi ý thay font<br/>Pipeline.apply_font()"]
    B -- "Font ảnh XNA<br/>SpriteFont / DynamicSpriteFont" --> D["xna_fonts + vifont<br/>ghép dấu từ nét chữ gốc"]
    B -- "Font trong .pak Unreal" --> E["Chưa tự xử lý:<br/>khuyên bật 'bỏ dấu'"]
    B -- "TextMeshPro không có dấu" --> F["Khuyên bật 'bỏ dấu'<br/>hoặc chế độ runtime"]
    D --> D1["Lấy dấu từ é è ã ê ă...<br/>dấu hỏi/trăng/ngã vẽ theo ô điểm ảnh<br/>dấu nặng từ '.', móc ơ/ư từ ''', gạch đ từ '-'"]
    D1 --> D2["Dựng lại chữ có sẵn bị lệch dòng (ơ/ư Terraria)"]
    D2 --> D3{"Game"}
    D3 -- "Terraria" --> D4["Thêm trang chữ mới vào 5 font<br/>-> ResourcePacks/GameVietsub/Content/Fonts"]
    D3 -- "Stardew" --> D5["Vá SpriteFont1/SmallFont/tinyFont<br/>+ BmFont cho SpriteText<br/>+ ngôn ngữ riêng 'TIẾNG VIỆT' (mã gvvi)"]
```

Font chỉ dựng lại khi chưa có hoặc khi đổi `FONT_VERSION` trong `xna_fonts.py` (dựng font Terraria mất vài chục giây).
Luôn xem ảnh xem trước (vẽ câu mẫu "Tiếng Việt: Người ơi, đừng quên những ngày ấy!" và đủ 134 chữ có dấu) trước khi
đưa cho người dùng.

---

## 9. Các mức kiểm chứng

Báo cáo cho người dùng **phải nói rõ đạt tới mức nào**.

```mermaid
flowchart LR
    L1["Mức 1<br/>Test tự động<br/>dữ liệu dựng giả"] --> L2["Mức 2<br/>Đọc file thật<br/>(chỉ đọc)"]
    L2 --> L3["Mức 3<br/>Ghi thử trên bản sao<br/>đọc lại khớp"]
    L3 --> L4["Mức 4<br/>Ghi bản dịch giả<br/>vào game thật"]
    L4 --> L5["Mức 5<br/>Người dùng xác nhận<br/>trong game"]
```

---

## 10. Bảng trạng thái theo engine

Cập nhật bảng này mỗi khi kiểm chứng thêm. "Mức" theo Mục 9. Số câu là số câu khác nhau quét được trên máy người dùng
(12/2026).

| Engine / game | Nguồn chữ | Cách ghi | Mức |
|---|---|---|---|
| **Stardew Valley** (MonoGame) | `.xnb` nén LZX: `Strings/*`, `Characters/Dialogue/*`, `Data/*` (theo cột) – ~14.555 câu | Gói Content Patcher `Mods/[CP] GameVietsub` + font có dấu + ngôn ngữ "TIẾNG VIỆT" | **5** ✅ |
| **Terraria** (XNA) | JSON nhúng trong `Terraria.exe` – ~17.335 câu | Resource Pack `Documents/My Games/Terraria/ResourcePacks/GameVietsub` + font có dấu | **5** ✅ |
| The Witcher 3 | `en.w3strings` (bản Remastered UTF-8) – ~85.078 | Mod `mods/modGameVietsub/content/en.w3strings` | 3 |
| Don't Starve Together | `strings.pot` trong `scripts.zip` – ~72.791 | Mod ngôn ngữ `mods/GameVietsub` | 3 |
| DAVE THE DIVER (Unity) | Bảng dữ liệu trong bundle Addressables – ~25.508 | Sửa bundle (sao lưu), bỏ bundle có CRC | 3 |
| Palworld, Lies of P... (Unreal) | `.locres` + FText trong asset – ~13.485 | `Game.locres` v1 trong `zz_GameVietsub_P.pak` | 3 |
| PUKEY (Unreal IoStore) | Bảng chữ đa ngôn ngữ trong `.ucas` – ~1.256 | **Chưa ghi được** (cần dựng gói IoStore); FText ghi qua `Game.locres` | 2 |
| Ori (Unity cũ) | Chuỗi thô MonoBehaviour – 555 → 2.754 | Sửa `.assets` (sao lưu) | 3 |
| Buckshot Roulette (Godot) | `.translation` trong `.pck` gắn vào exe – 185 | Nối bản mới vào cuối `.pck` (sao lưu) | 1 |
| Unity khác, Ren'Py, RPG Maker, Larian, file rời | Có từ các bản trước | Sửa file (sao lưu) / runtime BepInEx + XUnity | chưa ghi lại |
| FromSoftware (Sekiro...) | Chỉ khi đã có Mod Engine: dịch nốt phần thiếu | Ghi vào thư mục mod | chưa ghi lại |
| RE Engine, Northlight (Control), Frostbite (Dead Space), Sony (GoW, TLOU), 4A (Metro), Isaac, Dark Souls Remastered | Định dạng riêng / mã hóa | — | 0 câu |

---

## 11. Việc còn lại

1. **Ghi gói IoStore UE5** (`.utoc/.ucas` + `.pak` rỗng) để PUKEY và các game UE5 tương tự hiện được bản dịch.
2. Thử trong game (lên mức 5): Witcher 3, DST, DAVE, Palworld, Ori, Buckshot Roulette.
3. Font: BmFont Stardew đang dùng nét mảnh của font hội thoại (chữ gốc SpriteText là nét đậm); dấu nặng ở font to của
   Terraria hơi xa chữ.
4. Phần dịch: chuỗi bị game ghép từ nhiều mảnh (ví dụ "Day 19 of Spring") cần dịch theo ngữ cảnh ghép.
5. Nhóm 0 câu: Dark Souls Remastered (cần khóa giải mã), RE Engine, Isaac, sau đó các engine khó.

---

## 12. Lệnh hay dùng

```powershell
# Chạy toàn bộ test (không gọi mạng)
$env:QT_QPA_PLATFORM="offscreen"; .venv\Scripts\python -m pytest -q -p no:cacheprovider
```

```powershell
# Chạy ứng dụng
.venv\Scripts\python run_app.py
```

Quét thử một game (chỉ đọc) bằng Python:

```python
from pathlib import Path
from vietsub import detect
from vietsub.pipeline import extract_all

info = detect.detect(Path(r"D:\SteamLibrary\steamapps\common\Stardew Valley"))
units = extract_all(info.targets, print)
print(info.engine, len(units), len({u.source for u in units}))
print(info.notes, info.warnings)
```

Ghi bản dịch giả để thử trong game (chỉ khi người dùng cho phép, không tốn tiền):

```python
for t in info.targets:
    us = t.handler.extract(t.path)
    fake = {u.source: "Việt " + u.source for u in us if u.source[:1].isalpha()}
    t.handler.write(t.path, us, fake)
```
