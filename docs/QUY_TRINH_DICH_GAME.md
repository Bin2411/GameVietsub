# Bản đồ quy trình dịch game – GameVietsub

> **Dành cho AI / người phát triển tiếp theo.** Đọc hết tài liệu này trước khi sửa bất cứ phần nào liên quan tới
> quét, dịch hay ghi bản dịch vào game. Mọi bước phải tuân theo **Mục 1 – Quy tắc bắt buộc**. Khi thêm hỗ trợ cho
> một loại game mới, làm đúng **Mục 8 – Quy trình thêm định dạng mới** và **Mục 10 – Các mức kiểm chứng**.
>
> **Nguyên tắc số một: làm theo engine và định dạng, không làm theo từng game.** Kho game của người dùng có hàng
> chục nghìn tựa; app chỉ mở rộng được nếu mỗi bộ đọc/ghi chạy cho **mọi game cùng engine/định dạng**. Code không được
> rẽ nhánh theo tên game. Phần riêng của một game (nếu thật sự cần) là **hồ sơ dữ liệu** – xem **Mục 2**.
>
> Cập nhật lần cuối: 12/2026. Khi thay đổi quy trình, cập nhật luôn tài liệu này (sơ đồ + bảng trạng thái).

---

## Mục lục

1. [Quy tắc bắt buộc](#1-quy-tắc-bắt-buộc)
2. [Mô hình chung: engine → định dạng → cách ghi; hồ sơ game là ngoại lệ](#2-mô-hình-chung-engine--định-dạng--cách-ghi-hồ-sơ-game-là-ngoại-lệ)
3. [Sơ đồ tổng thể](#3-sơ-đồ-tổng-thể)
4. [Bản đồ mã nguồn](#4-bản-đồ-mã-nguồn)
5. [Bước 1 – Nhận diện engine](#5-bước-1--nhận-diện-engine)
6. [Bước 2 – Trích chữ](#6-bước-2--trích-chữ)
7. [Bước 3 → 6 – Lập kế hoạch, ước tính, dịch, ghi](#7-bước-3--6--lập-kế-hoạch-ước-tính-dịch-ghi)
8. [Quy trình thêm định dạng mới](#8-quy-trình-thêm-định-dạng-mới)
9. [Font tiếng Việt](#9-font-tiếng-việt)
10. [Các mức kiểm chứng](#10-các-mức-kiểm-chứng)
11. [Bảng trạng thái theo engine](#11-bảng-trạng-thái-theo-engine)
12. [Việc còn lại](#12-việc-còn-lại)
13. [Lệnh hay dùng](#13-lệnh-hay-dùng)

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
| 10 | **Không giả kết quả.** Chưa thử trong game thì nói "chưa kiểm chứng trong game"; nêu rõ mức kiểm chứng (Mục 10). | Người dùng quyết định dựa trên báo cáo. |
| 11 | Commit bằng danh tính trong repo (Bin2411 / email noreply). **Chỉ push khi người dùng nói "Đẩy lên GitHub".** | Quy ước của dự án. |
| 12 | Trả lời người dùng bằng **tiếng Việt**. | Người dùng là người Việt. |
| 13 | **Không viết code theo tên game.** Bộ đọc/ghi phải chạy cho mọi game cùng engine/định dạng; nhận file chứa chữ theo cấu trúc (header, type reader, schema), không theo tên file. Khác biệt riêng của một game → hồ sơ JSON (Mục 2.4), có ghi lý do. | Hàng chục nghìn game: không thể viết bộ dịch cho từng game. |

---

## 2. Mô hình chung: engine → định dạng → cách ghi; hồ sơ game là ngoại lệ

App không có "bộ dịch Stardew" hay "bộ dịch Terraria". App có **bộ xử lý theo engine và định dạng file**, chạy cho mọi
game dùng engine/định dạng đó. Một game cụ thể chỉ đi khác khi có **hồ sơ** (file JSON), và hồ sơ chỉ chứa dữ liệu.

### 2.1 Năm lớp xử lý

```mermaid
flowchart LR
    G["Thư mục game bất kỳ"] --> L1["Lớp 1 – Engine<br/>nhận theo dấu hiệu chung<br/>(UnityPlayer.dll, .pak, Content/*.xnb,<br/>.pck, www/data/System.json...)"]
    L1 --> L2["Lớp 2 – Vỏ chứa<br/>giải nén / giải mã gói<br/>(.pak, .utoc/.ucas, .assets, bundle,<br/>.pck, .xnb LZX/LZ4, zip, tài nguyên .NET)"]
    L2 --> L3["Lớp 3 – Định dạng chữ<br/>nhận theo cấu trúc, không theo tên<br/>(locres, I2, TextAsset, từ điển XNB,<br/>JSON/CSV/PO, w3strings...)"]
    L3 --> L4["Lớp 4 – Bộ chọn chữ<br/>đoán câu nào là lời hiển thị<br/>(lọc mã, tên nội bộ, lệnh kịch bản)"]
    L4 --> L5["Lớp 5 – Bộ ghi<br/>chọn theo hệ mod có sẵn,<br/>mặc định sửa tại chỗ + sao lưu"]
    L5 --> F["+ Font tiếng Việt<br/>theo loại font, không theo game"]
    P[("Hồ sơ game<br/>vietsub/data/profiles/*.json<br/>(ngoại lệ)")] -. "ghi đè lớp 4 / 5" .-> L4
    P -.-> L5
```

| Lớp | Câu hỏi | Ví dụ chung cho cả họ engine |
|---|---|---|
| 1. Engine | Game làm bằng gì? | `detect.py`: `Content/**/*.xnb` → mọi game XNA/MonoGame/FNA |
| 2. Vỏ chứa | Chữ nằm trong gói nào, nén/mã hóa gì? | `xnb_body()` giải LZX và LZ4 cho mọi file `.xnb` |
| 3. Định dạng chữ | File nào chứa chữ? | `main_reader()` đọc type reader trong header: `DictionaryReader<string,string>` là file chữ, bất kể tên |
| 4. Bộ chọn chữ | Phần nào là lời hiển thị? | `XnbRules` tự đoán: câu văn, cột lời văn, lời trong ngoặc kép |
| 5. Bộ ghi | Ghi bản dịch vào đâu để game đọc? | Mặc định: sửa `.xnb` tại chỗ (sao lưu). Có SMAPI → gói Content Patcher |
| Font | Font có đủ dấu không? | `find_fonts()` tìm mọi SpriteFont theo type reader; `patch_fonts_inplace()` thêm dấu |

### 2.2 Chọn bộ ghi – theo hệ mod, không theo game

```mermaid
flowchart TD
    A{"Engine/game có cơ chế nạp<br/>bản dịch hoặc mod chính thức?"} -- "có" --> M["Ghi gói mod / gói ngôn ngữ<br/>(UE: zz_*_P.pak, Witcher: mods/,<br/>Klei: mods/, SMAPI: Content Patcher,<br/>ReLogic: Resource Pack)"]
    A -- "không" --> B{"Định dạng ghi lại được<br/>(đã có bộ ghi khứ hồi)?"}
    B -- "có" --> C["Sửa file tại chỗ<br/>sao lưu trước, khôi phục được"]
    B -- "không" --> D{"Unity, chơi offline?"}
    D -- "có" --> R["Chế độ runtime<br/>BepInEx + XUnity"]
    D -- "không" --> X["Chỉ quét (đọc được),<br/>báo chưa ghi được"]
```

Bộ ghi theo hệ mod (SMAPI, ReLogic Resource Pack, UE `_P.pak`, mods/ của Witcher/Klei) phục vụ **mọi game của hệ đó**.
Hồ sơ game chỉ cần nói "game này dùng hệ mod nào" (`"writer": ...`).

### 2.3 Bộ chọn chữ chung cho dữ liệu dạng chuỗi (đã có cho XNB, dùng lại cho định dạng khác)

Áp dụng cho mỗi tài nguyên (một file từ điển/bảng), quyết định **một lần cho cả tài nguyên** (`XnbRules.shape`,
`_analyze`), rồi áp cho từng giá trị (`XnbRules.pieces`):

```mermaid
flowchart TD
    T["Tài nguyên (khóa → giá trị)"] --> S{"≥ 50% giá trị có cùng ký tự ngăn<br/>( / ^ | ) và số cột đều (≥ 3 cột,<br/>≥ 60% dòng cùng số cột)?"}
    S -- "không" --> TX["Kiểu 'text': mỗi giá trị là câu / nhãn"]
    S -- "có" --> FD["Kiểu 'fields': bản ghi nhiều cột<br/>cột là lời văn nếu ≥ 50% ô là lời văn"]
    TX --> V1{"Giá trị là?"}
    V1 -- "câu / nhãn tiếng Anh" --> W["Dịch cả giá trị"]
    V1 -- "dòng lệnh (tên lệnh camelCase,<br/>đối số số/true/false, mã có _ )" --> K["Bỏ qua"]
    V1 -- "có '/' hoặc lời trong ngoặc kép" --> Q["Chỉ dịch trường là lời văn<br/>và lời trong ngoặc kép"]
    FD --> V2["Dịch ô thuộc cột lời văn;<br/>ô có ngoặc kép: chỉ phần trong ngoặc;<br/>cột tên/mã/cờ: giữ nguyên"]
```

- **Lời văn** (`_prose`): ≥ 3 từ, hoặc 2 từ có dấu kết câu; ≥ 70% token là chữ (không tính mã `{0}`, `$h`, `#$b#`, `@`);
  là tiếng Anh; không có tên lệnh camelCase, không có định danh chứa `_`, không có đối số số/`true`/`false` khi không có
  dấu kết câu.
- **Tên riêng ngắn** (tên đồ vật, nhân vật) mặc định **không dịch** ở dữ liệu dạng cột – an toàn hơn vì cột tên thường
  trùng tên nội bộ mà game dùng làm khóa liên kết. Muốn dịch thì khai báo cột trong hồ sơ.
- Khi ghi, ký tự ngăn cột trong bản dịch được thay bằng `-`, ngoặc kép bằng `'`, để không vỡ bản ghi/kịch bản.
- Đo trên Stardew: bộ đoán chung lấy được **13.667** câu (≈ 94% so với hồ sơ thủ công 14.555), không lẫn dòng lệnh;
  phần thiếu chủ yếu là tên đồ vật.

### 2.4 Hồ sơ game (`vietsub/data/profiles/*.json`, đọc bởi `vietsub/profiles.py`)

Chỉ thêm hồ sơ khi **một trong hai** điều đúng:
1. Game có hệ mod nên ghi kiểu khác cách mặc định (`writer`).
2. Bộ chọn chữ chung cho kết quả sai với game đó, đã kiểm chứng (khai báo thư mục, tài nguyên bỏ qua, cột được dịch).

```json
{
  "id": "stardew_valley",
  "name": "Stardew Valley",
  "match": {"all": ["Content/Strings"], "any": ["Stardew Valley.dll", "Stardew Valley.exe"]},
  "writer": "smapi_content_patcher",
  "why": "Có SMAPI + Content Patcher; Data/* trộn tên nội bộ nên khai báo cột.",
  "xnb": {"dirs": ["Strings", "Characters/Dialogue", "Data"], "data_prefix": "Data/",
          "fields": {"Data/Quests": [1, 2, 3]}, "scripts": ["Data/Events", "Data/Festivals"]}
}
```

Quy định:
- `why` bắt buộc – để người sau biết khi nào có thể xóa hồ sơ (khi cách chung đã đủ tốt).
- Hồ sơ **không chứa code**, không được là lý do để thêm `if game == ...` vào code.
- Mỗi `writer` mới phải là bộ ghi theo **hệ mod** dùng lại được, không phải bộ ghi cho riêng một game.
- Test `tests/test_xna_generic.py::test_every_profile_file_is_valid` kiểm tra mọi hồ sơ.
- Hồ sơ hiện có: `stardew_valley` (SMAPI), `terraria` (ReLogic Resource Pack – chữ nằm trong exe).

---

## 3. Sơ đồ tổng thể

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

## 4. Bản đồ mã nguồn

| Nhóm | File | Vai trò |
|------|------|---------|
| Điều phối | `vietsub/pipeline.py` | `extract_all`, `Pipeline.scan/plan/translate/apply/apply_runtime/restore` |
| Nhận diện | `vietsub/detect.py` | `detect(root) -> EngineInfo` (chọn handler theo engine) |
| Dịch | `vietsub/translator.py` | Prompt hệ thống (`build_system_prompt`), gọi Claude, Batch API |
| | `vietsub/owned.py` | Game đã mua chưa cài: appid từ `appcache/packageinfo.vdf` (`steam.owned_appids`, bỏ gói 0), tên/loại tra qua `IStoreBrowseService/GetItems` rồi lưu `owned_apps.json`; app theo dõi packageinfo.vdf để tự hiện game vừa mua |
| | `vietsub/gpu_guard.py` | Chế độ bảo vệ máy khi dịch bằng AI trên máy: nghỉ giữa lô, đọc nhiệt độ GPU bằng `nvidia-smi` (vượt ngưỡng thì chờ nguội), giới hạn phút mỗi buổi (dừng, lưu tiến độ, `RunReport.stopped_by_guard`) |
| | `vietsub/local_llm.py` | Dịch bằng AI chạy trên máy qua Ollama (`Settings.engine = "ollama"`, model `ollama:<tên>`, giá 0): cùng giao diện `translate()` nên dùng chung bảo vệ thẻ, bộ nhớ dịch, dịch lại câu lỗi; lô nhỏ (`local_batch_items`), một lô một lúc, đầu ra ép JSON schema |
| | `vietsub/placeholders.py` | Bảo vệ biến/thẻ thành `⟦n⟧`, khôi phục và kiểm tra |
| | `vietsub/optimize.py` | Lọc tiếng Anh (`looks_english`), tên riêng, gộp chuỗi chỉ khác số |
| | `vietsub/common_phrases.py` | Từ điển câu phổ biến (miễn phí) |
| | `vietsub/tm.py` | Bộ nhớ dịch (dịch rồi không trả tiền lại) |
| | `vietsub/cost.py` | Ước tính token / chi phí, `Budget` (trần tiền) |
| Ghi / an toàn | `vietsub/backup.py` | Sao lưu, khôi phục, áp lại bản dịch. `backup_tail(path, head=N)`: file lớn chỉ được nối thêm (gói `.rmdp`, `.psarc`) – lưu kích thước gốc và N byte đầu (mục lục), khôi phục = cắt file + chép lại phần đầu. Bộ ghi có `manages_backup = True` tự sao lưu (pipeline không chép cả file đích). Khôi phục gặp file đã đổi sau khi Việt hóa (Steam cập nhật hoặc bị sửa ngoài app): không ghi đè và **không xóa bản gốc** – chuyển sang `stale/<thời điểm>/` (trước đây bản gốc bị xóa rồi lần ghi sau sao lưu nhầm file đã sửa làm “bản gốc”). Khôi phục xong mà không còn gì giữ lại thì xóa luôn thư mục sao lưu của game |
| | `vietsub/runtime.py` | Chế độ không sửa file game (BepInEx + XUnity) |
| | `vietsub/fonts.py` | Kiểm tra / thay font TTF/OTF |
| | `vietsub/safety.py` | Kiểm tra link/file Việt hóa tải về |
| Định dạng | `vietsub/formats/base.py` | `TextUnit`, `Handler`, `is_translatable`, đọc/ghi giữ mã hóa |
| | `vietsub/formats/generic.py` | JSON, CSV, PO, XML, INI... (file chữ rời) |
| | `vietsub/formats/sqlite_text.py` | Bảng chữ SQLite `Id → Content` (file `.db`/`.sqlite`/`.bytes` có header chuẩn). Nhận bảng theo cột (mã câu + chữ), mỗi ngôn ngữ một file/cột/dòng đều được; khóa `bảng\|cột\|mã câu` để khớp bản chính thức và bản cập nhật. Ghi trên bản sao rồi thay file; có `-wal`/`-journal` (game đang mở) thì từ chối |
| | `formats/renpy.py`, `rpgmaker.py` | Ren'Py, RPG Maker |
| | `formats/unity.py`, `addressables.py` | Unity: TextAsset, I2, bảng dữ liệu, MonoBehaviour, Addressables |
| | `vi_fonts.py`, `data/fonts/` | Font tiếng Việt dùng chung (Noto Sans / Noto Serif, SIL OFL 1.1, kèm `OFL.txt`): font dự phòng cho engine đọc TTF, hoặc vẽ chữ khi không ghép được dấu từ font của game |
| | `formats/northlight.py`, `binfnt.py` | Northlight (Remedy: Control): chỉ mục `.bin` + gói `.rmdp`, `string_table.bin` của gói tiếng Anh; ghi = nối vào cuối gói + sửa vị trí/kích thước/CRC32 trong `.bin`. Font SDF `.binfnt` (atlas R16F): ghép dấu (vẽ từ font TTF đủ chữ Việt, lấy phần chênh lệch chữ có dấu − chữ gốc) vào chữ gốc của atlas, nới cao atlas. Font TTF/OTF của giao diện HTML (Coherent GT) thiếu chữ Việt → thay bằng font cùng gói có đủ chữ Việt, giữ tên họ cũ |
| | `formats/psarc.py`, `naughtydog.py` | PSARC nén Oodle (gọi `oo2core_*_win64.dll` có sẵn của game), ghép tên ↔ mục theo MD5 tên. Naughty Dog (TLOU Part I): `text2/eng.{common,subtitles,subtitles-systemic}`; mục lục không còn chỗ nên dải khối mượn của bảng chữ ngôn ngữ lớn nhất (tiếng Thái), bảng đó trỏ về tiếng Anh gốc |
| | `formats/frostbite.py`, `ttf_vi.py` | Frostbite đời mới (Dead Space 2023): `Data/layout.toc` (DbObject, `installChunks` + `persistentIndex` → thư mục cas), mục lục nhị phân `.toc` ký số `00 D1 CE 01` (nội dung từ 0x22C, tên bundle mã Huffman, bundle nằm ngay trong toc: danh sách cas id/vị trí/cỡ), bản kê bundle (SHA1 của dữ liệu nén, cỡ gốc res), khối cas zstd (`compression.zstd` của Python 3.14). Chữ: res bảng chữ trong `loctext/en.toc` (mục mã câu → số thứ tự, câu UTF-8). Ghi = ghi đè tại chỗ trong cas, đúng vị trí và cỡ nén cũ (zstd mức cao, phần thừa lấp bằng skippable frame), sửa cỡ gốc + SHA1 trong bản kê; **không sửa toc** vì có chữ ký. Sao lưu theo đoạn (`BackupManager.backup_ranges`). Font: res TTF thô (kiểu `0x063994C5`) trong bundle có "font" → `ttf_vi.add_vietnamese` |
| | `formats/ttf_vi.py` | Thêm chữ Việt vào font TTF/OTF giữ nét gốc (dùng `swf_font.Builder` với `overlap=True`: ơ ư = o/u + móc cắt từ Noto, đ Đ = d/D + gạch theo độ dày nét, Đ dùng Ð nếu có). CFF đổi sang glyf. Chỉ font Latin (`is_latin_text_font`) |
| | `formats/re_msg.py` | RE Engine: file chữ GMSG (vùng chữ mã hóa XOR), gói KPKA bản 4 (nhận file chữ theo dấu hiệu `GMSG`). Hiện dùng để nhận ra bản Việt hóa đã cài (natives/ hoặc gói patch) |
| | `formats/air_xml.py`, `swf_font.py` | Adobe AIR / Flash: bảng dịch XML nhiều ngôn ngữ `*translation*.xml` cạnh `.swf` (ghi vào thẻ ENGLISH/English/General); thêm chữ Việt dạng nét vector vào font nhúng DefineFont2/3 của `.swf` (chạy ở `finalize`). `air_sign.py`: gói có `META-INF/signatures.xml` thì sửa file xong phải ký lại (runtime báo "invalid license" rồi thoát): tính lại SHA-256 từng file + Manifest (c14n), ký RSA-SHA256 bằng khóa tự ký của app (`air_signing_key.json` trong thư mục dữ liệu), bỏ dấu thời gian xades. Gói có giấy phép HARMAN (`META-INF/AIR/license.txt`, `air_sign.program_locked`): giấy phép khóa nội dung file `.swf` chính (sửa `.swf` dù đã ký lại vẫn báo lỗi), file XML thì sửa được → không thêm chữ vào font, bản dịch ghi **không dấu**. Đã thử (12/2026, Rusty Lake Paradise): ký lại gói gốc → chạy; sửa XML + ký lại → chạy; sửa `.swf` + ký lại → "invalid license". Chọn English thì game Rusty Lake dùng chữ tiếng Anh viết sẵn trong `.swf`, chỉ đọc XML cho ngôn ngữ khác → bản dịch ghi thêm vào cột ngôn ngữ chữ Latin ít dùng (`SLOT_TAGS`: Danish trước), người chơi chọn "Dansk" |
| | `formats/unity_tmp.py` | Unity TextMeshPro: thêm font động có chữ Việt làm dự phòng cho font TMP thiếu (chạy ở `finalize` của bộ ghi Unity) |
| | `formats/fs_font.py` | Font FromSoftware (Dark Souls): CCM bản DS1 + TPF (DDS DXT5), thêm chữ có dấu |
| | `formats/sjson_text.py` | Supergiant (Hades, Hades II, Pyre, Transistor): `Content/Game/Text/en/*.en.sjson`, font theo `Fonts.sjson` |
| | `formats/unreal.py`, `ue_pak.py`, `ue_assets.py`, `ue_iostore.py`, `ue_hash.py` | Unreal: `.locres`, `.pak`, FText trong asset, IoStore UE5 (đọc + ghi container vá; CityHash64, BLAKE3) |
| | `formats/larian.py` | Baldur's Gate 3 / DOS2 (LSPK) |
| | `formats/fromsoft.py` | FromSoftware (chỉ khi đã có Mod Engine) |
| | `formats/godot.py` | Godot `.pck` (`.translation`). Font Latin `.fontdata` (FontFile, nén RSCC/zstd) thiếu chữ Việt được thêm chữ (`ttf_vi`) khi ghi: không thêm thì Godot mượn chữ font khác và ghép "A" của font chính với dấu của font khác → dấu lệch (Buckshot Roulette: "THOÁT"). Thêm cả vào font CJK có đủ chữ Latin (DotGothic16). FontFile nhúng thẳng trong theme/scene (`.res`/`.scn`, thường WOFF2 kèm ảnh chữ vẽ sẵn): thiếu chữ Việt thì thêm, đã có thì làm dày nét dấu (`ttf_vi.thicken_marks`), rồi dời offset tài nguyên con. Font chấm điểm / hạt dính liền (fake receipt): dấu dựng bằng chính chấm/hạt của font (mẫu `DOT_MARKS`/`DOT_MARKS_BOLD`), hạt dính nhau, sát chữ – game vẽ menu ~12 px, lọc bỏ điểm mờ và **cắt phần cao hơn ascent của font**: dấu mảnh, hạt lẻ hay dấu quá cao đều mất (CHỌN→CHON, NGƯỜI mất dấu huyền). Muốn biết chữ nào do font nào vẽ: tạm xóa mỗi font một chữ khác nhau rồi xem chữ nào biến mất (ghi kiểu hoàn tác được, không qua sao lưu) |
| | `formats/w3strings.py` | The Witcher 3 |
| | `formats/sms_wad.py` | Santa Monica Studio `.wad` (God of War): MSGS_TXT, dựng lại wad, khớp bản Việt có sẵn theo file thoại |
| | `formats/smf_font.py` | Font SMF3 (distance field) của engine đó: đọc/ghi, ghép chữ tiếng Việt, nới atlas; ghi kèm khi ghi wad |
| | `formats/klei.py` | Don't Starve Together |
| | `formats/dotnet_res.py` | Terraria (JSON nhúng trong .exe) |
| | `formats/xnb.py`, `lzx.py` | Mọi game XNA/MonoGame/FNA: đọc/ghi từ điển chuỗi `.xnb` (LZX, LZ4), bộ chọn chữ chung `XnbRules`; bộ ghi mặc định `XnbHandler` (tại chỗ) và bộ ghi SMAPI `XnbContentPatcherHandler` |
| | `formats/spritefont.py`, `vifont.py`, `xna_fonts.py` | Font ảnh XNA: đọc/ghi, ghép dấu tiếng Việt; `find_fonts` / `patch_fonts_inplace` cho mọi game |
| Hồ sơ | `vietsub/profiles.py`, `vietsub/data/profiles/*.json` | Ngoại lệ theo game (dữ liệu, không phải code) – Mục 2.4 |
| Giao diện | `gui/app.py` … | PySide6 |
| Test | `tests/` | pytest, không gọi mạng |

---

## 5. Bước 1 – Nhận diện engine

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
    R10 -- "không" --> R11{"Hồ sơ game khớp?<br/>profiles.match(root)"}
    R11 -- "writer = ReLogic" --> E12["XNA/FNA: Resource Pack"]
    R11 -- "không / khác" --> R12{"XNA/MonoGame/FNA?<br/>Content/**/*.xnb"}
    R12 -- "có + writer SMAPI" --> E11["Gói Content Patcher"]
    R12 -- "có" --> E11b["Chung: sửa .xnb tại chỗ<br/>+ thêm dấu vào font"]
    R12 -- "không" --> R13{"data.win / .xp3?"}
    R13 -- "có" --> E13["GameMaker / Kirikiri: chưa hỗ trợ"]
    R13 -- "không" --> E14["Không rõ engine:<br/>tìm file chữ rời"]
```

Sau `_detect`, `detect()` thêm cảnh báo nếu có thư mục `EasyAntiCheat` / `BattlEye`.

---

## 6. Bước 2 – Trích chữ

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

## 7. Bước 3 → 6 – Lập kế hoạch, ước tính, dịch, ghi

### 7.1 Lập kế hoạch (`Pipeline.plan`) – thứ tự lấy bản dịch, rẻ nhất trước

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

### 7.2 Ước tính → xin phép → dịch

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

### 7.3 Ghi (`Pipeline.apply`)

1. Dựng `mapping: nguồn -> bản dịch` (thêm lại khoảng trắng đầu/cuối; tùy chọn bỏ dấu `strip_diacritics`).
2. Gom `TextUnit` theo file đích; với mỗi file có chuỗi được dịch: `backup.backup(path)` → `handler.write(path,
   units, mapping)` → `backup.record_written(path)`.
3. Bước hoàn tất của bộ ghi: handler nào có `finalize(backup, log)` được gọi **một lần** (vd. `XnbHandler` thêm dấu vào
   mọi font của game, có sao lưu). Một đối tượng handler dùng chung cho mọi đích của game để bước này chạy một lần.
4. Đóng gói lại `.pak` nếu đã giải nén bằng repak.
5. Kiểm tra font (`check_fonts`) và báo chữ thiếu dấu.

**Hợp đồng `handler.write(path, units, translations)`**

- `translations` là map **chuỗi gốc → bản dịch** (không phải theo key). Handler tự đọc lại nguồn, thay chuỗi có trong
  map, giữ nguyên phần còn lại.
- Trả `True` nếu đã ghi file, `False` nếu không có gì thay đổi.
- Không được làm mất cấu trúc: ký tự điều khiển, lệnh kịch bản, căn lề 4 byte, độ dài tiền tố, CRC...
- Ghi vào gói/mod riêng thì `path` là file đích của gói (ví dụ `pack.json`, `content.json`, `zz_GameVietsub_P.pak`).

---

## 8. Quy trình thêm định dạng mới

Làm tuần tự; không bỏ bước. Mỗi bước có tiêu chí "xong".

```mermaid
flowchart TD
    A0["0. Xác định HỌ engine/định dạng<br/>(không phải tên game); tìm ≥ 2 game cùng họ"] --> A
    A["1. Khảo sát chỉ đọc<br/>tìm file chữ: cấu trúc, header, nén, mã hóa"] --> B["2. Tham khảo mod cộng đồng<br/>(nếu có) để biết cách game nhận bản dịch"]
    B --> C["3. Viết bộ đọc trong vietsub/formats/<br/>đọc + ghi khứ hồi giống hệt"]
    C --> C2["3b. Nhận file chữ theo cấu trúc<br/>(header / type / schema), không theo tên"]
    C2 --> D["4. Viết Handler<br/>extract(): TextUnit + key ổn định<br/>write(): theo hợp đồng Mục 7.3"]
    D --> E["5. Thêm nhánh vào detect.py<br/>đúng thứ tự, kèm notes/warnings"]
    E --> E2["5b. Thử bộ chọn chữ chung trước;<br/>chỉ thêm hồ sơ khi chung sai (Mục 2.4)"]
    E2 --> F["6. Test tests/test_*.py<br/>dữ liệu dựng giả + skipif cho game thật"]
    F --> G["7. Quét chỉ đọc game thật<br/>đếm câu, xem mẫu ngẫu nhiên, lọc rác"]
    G --> H["8. Ghi thử ra thư mục tạm / bản sao"]
    H --> I["9. Ghi bản dịch giả vào game thật<br/>(khi người dùng cho phép)"]
    I --> J["10. Người dùng mở game xác nhận<br/>chữ hiện + dấu đúng + không lỗi"]
    J --> K["11. Cập nhật Mục 11 tài liệu này"]
```

Tiêu chí từng bước:

| Bước | Xong khi |
|------|---------|
| 0 | Ghi rõ họ engine/định dạng. Có ≥ 2 game cùng họ để thử (trên máy người dùng hoặc dữ liệu dựng giả); không có thì ghi "mới thử 1 game". |
| 1 | Biết chữ tiếng Anh nằm ở file nào, định dạng gì, có nén/mã hóa/CRC không. Ghi ra trong docstring của module. |
| 3 | Đọc rồi ghi lại file gốc cho ra **nội dung giống hệt** (hoặc chỉ khác thứ tự không ảnh hưởng). |
| 3b | Không có tên file/tên game cố định trong code đọc chữ. |
| 4 | Key không đổi giữa hai lần quét; chỉ lấy chữ hiển thị (không lấy tên nội bộ, ID, lệnh). |
| 5b | So kết quả bộ chọn chung với kiểm tra tay: ≥ 20 mẫu không có lệnh/mã bị lấy nhầm. Ghi số câu chung / hồ sơ. |
| 6 | `pytest` xanh, test không cần mạng; test dùng game thật có `skipif`. |
| 7 | Số câu hợp lý; xem ≥ 20 mẫu ngẫu nhiên không có rác (mã, tiếng nước khác, tên nội bộ). |
| 9 | Dùng bản dịch giả: thêm `"Việt "` vào đầu câu **chỉ khi câu bắt đầu bằng chữ cái** (để không phá lệnh như `$q`, `{0}`). |
| 10 | Có ảnh chụp hoặc log từ người dùng. Chỉ khi đó mới ghi "đã kiểm chứng trong game". |

**Bài học đã gặp** (tránh lặp lại):

- Dữ liệu dạng nhiều trường: dịch nhầm cột tên nội bộ làm game mất liên kết đồ vật. Bộ chọn chung chỉ dịch cột lời
  văn; cột tên chỉ dịch khi hồ sơ khai báo (Stardew `Data/*`).
- Ký tự `^` hay `/` có thể là xuống dòng trong thư chứ không phải ngăn cột: chỉ coi là bản ghi khi số cột đều.
- Lời đã dịch không còn là tiếng Anh nên quét lại sau khi ghi sẽ không thấy nữa – muốn dịch lại phải khôi phục trước.
- Kịch bản sự kiện: chỉ dịch phần trong ngoặc kép; thay `"` trong bản dịch bằng `'`, thay `/` bằng `-`.
- Unreal: không sửa asset, thêm vào `Game.locres` (v1) trong gói vá; mã băm nguồn = `zlib.crc32` trên UTF-16 đệm 4 byte.
- Unity: đọc chuỗi thô chỉ khi nguồn chuẩn quá ít (xem Mục 6).
- Stardew: game **không đổi thẳng giữa hai ngôn ngữ do mod thêm** – phải chọn English trước.
- Mã câu phụ đề có thể khác nhau giữa các slot ngôn ngữ của cùng một game (God of War): đối chiếu bằng khóa ổn định
  (tên file thoại + thứ tự dòng), không bằng mã. Luôn kiểm tra mẫu cặp câu trước khi tin việc khớp.
- Font Terraria lưu không nén: bỏ trang chỉ chứa chữ Hán (217 MB → 17 MB).
- Font distance field: đừng đoán vị trí ảnh – vẽ khung glyph đè lên atlas để kiểm (God of War lệch 12 px vì tưởng
  header texture ở đầu). Ô "thiếu chữ" có thể mang mã của chữ có dấu: luôn kiểm ảnh nguồn trước khi lấy dấu.

### 8.1. Công thức: game Frostbite (mục lục `.toc` có chữ ký + `cas`)

Đã ra chữ trong game với Dead Space 2023 (24/12/2026). Chi tiết từng byte nằm trong docstring của `formats/frostbite.py`.

**Nhận dạng:** có `Data/layout.toc`; các file `Data/<nền tảng>/*.toc` mở đầu `00 D1 CE 01`, nội dung nhị phân từ 0x22C.

**Đường đi tới chữ:** `loctext/en.toc` → bundle (tên mã Huffman) → bản kê bundle + res bảng chữ, cả hai nằm trong
`cas` (thư mục cas tra theo `persistentIndex` trong `layout.toc`) → khối zstd → bảng mã câu + câu UTF-8.

**Các bước:**

1. Quét: chỉ lấy câu có mã xuất hiện ở ít nhất một ngôn ngữ khác; còn lại là chữ nội bộ (Dead Space: 10.678 → 7.504 câu).
2. Dịch như bình thường. Nếu game đang mang bản dịch cũ hoặc bản dịch giả thì **khôi phục trước**, vì câu đã có tiếng
   Việt bị coi là dịch rồi.
3. Ghi đè tại chỗ trong `cas`: đúng vị trí, đúng cỡ nén cũ. Chọn mức zstd còn vừa ô, phần thừa lấp bằng skippable frame
   (`compress_to`). Không vừa thì bỏ trống câu nội bộ; vẫn không vừa thì báo và không ghi.
4. Sửa cỡ gốc + SHA1 (của dữ liệu nén) trong bản kê của **mọi** bundle trỏ tới ô đó (font dùng chung cho nhiều ngôn ngữ).
5. Font: thêm chữ Việt (`ttf_vi`), bỏ hinting (`slim_font`), ghi cùng cách. Font ký hiệu không vừa ô thì giữ nguyên.
6. Sao lưu theo đoạn bằng `BackupManager.backup_ranges`; khôi phục phải trả lại trùng từng byte.

**Không làm:** không sửa file `.toc`. Cách nối vào cuối `cas` rồi sửa vị trí trong `.toc` làm game sập ngay khi mở.

**Kiểm tra khi thử game Frostbite khác:** kiểu nén của khối (0x0F70 zstd đọc được, Oodle thì chưa); bảng chữ có đúng bố
cục này không (một số game dùng bảng chữ mã Huffman); mọi file `.toc` không đổi byte nào sau khi ghi; trong game chọn
ngôn ngữ chữ English. Game có chống gian lận / chơi mạng thì không ghi.

---

## 9. Font tiếng Việt

```mermaid
flowchart TD
    A["Sau khi ghi bản dịch"] --> B{"Loại font của game"}
    B -- "TTF/OTF rời<br/>hoặc font trong Unity .assets" --> C["fonts.check_font_file()<br/>thiếu chữ -> gợi ý thay font<br/>Pipeline.apply_font()"]
    B -- "Font ảnh XNA<br/>SpriteFont / DynamicSpriteFont" --> D["xna_fonts + vifont<br/>ghép dấu từ nét chữ gốc"]
    B -- "Font trong .pak Unreal" --> E["Chưa tự xử lý:<br/>khuyên bật 'bỏ dấu'"]
    B -- "Font SMF3 trong .wad<br/>(Santa Monica Studio)" --> G["smf_font: ghép trong distance field<br/>(hợp hai hình = lấy max)"]
    G --> G1["Dấu sắc/huyền/ngã: é-e, ò-o, ã-a<br/>dấu mũ: č-c lật dọc; nặng '.'; móc ’ xoay 180°<br/>hỏi / trăng / gạch đ: vẽ vector rồi tính trường"]
    G1 --> G2["Xếp glyph mới (skyline) dưới phần atlas đã dùng<br/>nới cao atlas nếu cần, sửa header GNF"]
    B -- "TextMeshPro không có dấu" --> F["Khuyên bật 'bỏ dấu'<br/>hoặc chế độ runtime"]
    D --> D1["Lấy dấu từ é è ã ê ă...<br/>dấu hỏi/trăng/ngã vẽ theo ô điểm ảnh<br/>dấu nặng từ '.', móc ơ/ư từ ''', gạch đ từ '-'"]
    D1 --> D2["Dựng lại chữ có sẵn bị lệch dòng (ơ/ư Terraria)"]
    D2 --> D3{"Bộ ghi"}
    D3 -- "mặc định (mọi game XNA)" --> D6["find_fonts: mọi SpriteFont/DynamicSpriteFont<br/>theo type reader -> patch_fonts_inplace<br/>(sao lưu, ghi đè tại chỗ)"]
    D3 -- "ReLogic Resource Pack" --> D4["Thêm trang chữ vào mọi font<br/>-> gói Resource Pack, bỏ trang chữ Hán"]
    D3 -- "SMAPI Content Patcher" --> D5["Vá font hội thoại + BmFont cho SpriteText<br/>+ ngôn ngữ riêng 'TIẾNG VIỆT' (mã gvvi)"]
```

Font chỉ dựng lại khi chưa có hoặc khi đổi `FONT_VERSION` trong `xna_fonts.py` (dựng font Terraria mất vài chục giây).

Font SMF3 (God of War): bản ghi glyph 24 byte, toạ độ 1/8 px; texture 8-bit tuyến tính, **dữ liệu bắt đầu ngay đầu
mục** (12 byte thừa ở cuối); distance field tăng ≈ 16,7 mỗi px vào trong; **game vẽ nét ở mức ≈ 127** (khung glyph
nằm trong đường 82 khoảng 2,7 px) – dựng nét mới theo mức 82 thì nét mảnh (dấu hỏi, gạch đ, dấu trăng) biến mất
trong game. Glyph "ô thiếu chữ" (ví dụ
`¸ ğ İ` trong font God of War là cùng một hình hộp có dấu ?) bị loại khỏi nguồn dấu nhờ so ảnh (`FontAtlas._tofu`).
Header GNF có hash 8 byte theo nội dung (chưa rõ thuật toán): app thay bằng hash của ảnh mới, như bản mod Việt hóa
cộng đồng đã làm – đã thử trong game: game nhận font mới.
**Chữ hoa tự động**: engine tự viết hoa tiêu đề/nút nhưng hàm viết hoa chỉ biết Latin-1, Latin mở rộng A và Kirin
(thử bằng dòng mẫu trong game); `ư ơ ụ ắ ờ ể…` ở lại chữ thường ("MụC TIÊU"). App gán mỗi cặp chữ Việt thường/hoa
ngoài các dải đó vào một cặp mã thường/hoa còn trống trong dải (`smf_font.plan_aliases`, ví dụ ụ/Ụ → ŋ/Ŋ), cho glyph
của mã thay thế trỏ đúng ô chữ Việt, và đổi mã khi ghi văn bản. Lần đọc sau nhận ra bảng này từ font và đọc ngược về
chữ Việt (`sms_wad._decoder`). Dải viết hoa được: `sms_wad.CASE_RANGES`.
Bài học khi thử trong game: móc ư/ơ phải gắn ra ngoài mép phải (đặt giữa mép thì với U móc chìm vào thân, game vẽ
nhỏ không thấy) và chữ sau ư/ơ không được kéo sát (kerning âm) kẻo đè móc; dấu của i dính vào thân nên `ì` lấy `í`
của font lật ngang thay vì ghép rời.
Luôn xem ảnh xem trước (vẽ câu mẫu "Tiếng Việt: Người ơi, đừng quên những ngày ấy!" và đủ 134 chữ có dấu) trước khi
đưa cho người dùng.

---

## 10. Các mức kiểm chứng

Báo cáo cho người dùng **phải nói rõ đạt tới mức nào**.

```mermaid
flowchart LR
    L1["Mức 1<br/>Test tự động<br/>dữ liệu dựng giả"] --> L2["Mức 2<br/>Đọc file thật<br/>(chỉ đọc)"]
    L2 --> L3["Mức 3<br/>Ghi thử trên bản sao<br/>đọc lại khớp"]
    L3 --> L4["Mức 4<br/>Ghi bản dịch giả<br/>vào game thật"]
    L4 --> L5["Mức 5<br/>Người dùng xác nhận<br/>trong game"]
```

---

## 11. Bảng trạng thái theo engine

Cập nhật bảng này mỗi khi kiểm chứng thêm. "Mức" theo Mục 10. Số câu là số câu khác nhau quét được trên máy người dùng
(12/2026).

Cột **Phạm vi** cho biết bộ xử lý dùng chung cho cả họ engine hay mới chỉ cho một game. Mục tiêu: mọi dòng là "chung".

| Họ engine / định dạng | Phạm vi | Nguồn chữ | Cách ghi | Game đã thử (mức) |
|---|---|---|---|---|
| **XNA / MonoGame / FNA** – `.xnb` | Chung | Từ điển chuỗi `.xnb` (LZX, LZ4), nhận theo type reader; bộ chọn chữ chung | Sửa `.xnb` tại chỗ + thêm dấu vào mọi font; SMAPI → gói Content Patcher | Stardew (5, qua hồ sơ SMAPI); bộ chung: game giả dựng từ file Stardew (3) |
| **XNA/FNA – JSON nhúng trong exe .NET** | Một game | JSON ngôn ngữ trong tài nguyên .NET | ReLogic Resource Pack + font | Terraria (5). Cần: bộ ghi tài nguyên .NET chung |
| **REDengine 3** – `.w3strings` | Chung cho họ (mới có 1 game) | `content/**/en.w3strings` | Mod trong `mods/` | Witcher 3 (3) |
| **Klei** – `strings.pot` | Chung cho họ (mới có 1 game) | `.pot` trong `scripts.zip` | Mod ngôn ngữ `mods/` | DST (3) |
| **Unity** – TextAsset, I2, bảng dữ liệu, MonoBehaviour, Addressables | Chung | Asset/bundle | Sửa asset (sao lưu) / runtime BepInEx + XUnity. Font ảnh SDF CCFont/BitmapFont của Catlike Coding (`unity_ccfont.py`): ghép thêm chữ Việt vào ảnh và bảng chữ. Font TMP (`unity_tmp.py`): font nào cả chuỗi dự phòng thiếu chữ Việt thì thêm font động cùng file có nguồn đủ chữ Việt (Roboto, Noto...) vào cuối danh sách dự phòng | DAVE (4): ghi 28.751 câu, game tải được bundle đã sửa, chữ thân hiện "Việt"; font tiêu đề Snowstorm/Apotek hiện ô vuông → đã thêm dự phòng Roboto, chờ thử; Ori (3) |
| **Unreal** – `.locres`, FText | Chung | `.locres` + FText trong asset | `Game.locres` trong `zz_GameVietsub_P.pak` | Palworld, Lies of P (3) |
| **Unreal UE5 IoStore** | Chung | Bảng chữ đa ngôn ngữ trong package `.ucas` | Container vá `zz_GameVietsub_P.utoc/.ucas` + `.pak` rỗng v11 (package đã sửa, đúng mã chunk của game) | PUKEY (5): 1.371 câu, ra chữ trong game; bộ ghi dựng lại gói Việt hóa cộng đồng trùng từng byte |
| **Godot** – `.translation` trong `.pck` | Chung | `.pck` | Nối bản mới vào cuối `.pck` (sao lưu). Font: Godot 4 tự mượn font hệ thống cho chữ thiếu (không cần sửa font) | Buckshot Roulette (5): 377 câu, menu "Việt START" hiện đủ dấu |
| **Ren'Py, RPG Maker MV/MZ, Larian, file chữ rời** | Chung | Script/JSON/gói | Sửa file (sao lưu) | Chưa ghi lại |
| **SQLite** – bảng `Id → Content` | Chung | `.db`/`.sqlite`/`.bytes` rời, không mã hóa | Sửa cột tiếng Anh tại chỗ (sao lưu) | Chỉ dữ liệu dựng giả (1). Bảng `MultiText` của Wuthering Waves cùng dạng này nhưng nằm trong `.pak` mã hóa, app không mở gói đó |
| **FromSoftware** | Chung (khi có Mod Engine hoặc dữ liệu đã giải nén) | `.msgbnd.dcx` (DCX zlib > BND4/BND3 > FMG bản 2/1) trong `mods/msg/engus` hoặc `msg/ENGLISH` | Ghi vào thư mục mod / sửa gói chữ rời tại chỗ (sao lưu). Font `font/english/*.ccm.dcx` + `.tpf.dcx` (`fs_font.py`): thêm 102 chữ có dấu, đặt vào chỗ trống của trang ảnh (chỉ nén lại DXT5 dải có chữ mới), hết chỗ thì thêm trang ảnh mới; chữ hoa có dấu chồng được ép thấp phần trên cho vừa dòng (CCM không có độ dời dọc) | Sekiro; Dark Souls Remastered (3): BND3 + FMG bản 1 đọc/ghi trùng từng byte trên bản fr gốc; CCM/TPF gốc đọc/ghi trùng từng byte, font ghép kiểm tra bằng ảnh |
| **Santa Monica Studio** – `.wad` (`r_lang_<mã>.wad`, mục `MSGS_TXT`) | Chung cho họ (God of War 2018; Ragnarök cùng engine, chưa thử) | Văn bản `*mã*\nlời`; phụ đề có dòng `[[S:...]]` | Sửa `r_lang_en.wad` tại chỗ (sao lưu), dựng lại wad + autopad; thêm 116 chữ có dấu vào 3 font SMF3 (GodOfWar, Copperplate, Sony; bỏ font Icons), atlas 1024×512 → 1024×1024; 47 cặp mã thay thế để game tự viết hoa đúng. Font: đã thử trong game (mức 4) | God of War (3): 28.075 câu, 23.326 lấy lại từ bản Việt hóa có sẵn (khớp phụ đề theo file thoại) |
| **Supergiant** – `.sjson` (`Content/Game/Text/<mã>/*.<mã>.sjson`) | Chung cho họ (Hades II; Hades, Pyre, Transistor cùng định dạng, chưa thử) | Mục `{ Id DisplayName Description }` trong mảng `Texts`; câu thoại có `Speaker` (dùng làm ngữ cảnh) | Sửa file `en` tại chỗ (sao lưu), chỉ thay phần chữ của chuỗi; thêm chữ có dấu vào các font `default` trong `Fonts.sjson` (SpriteFont kiểu Supergiant: không có type reader, texture Alpha8, thêm 1 số nguyên sau khoảng cách chữ) | Hades II (5): ghi thử "Việt …" ra chữ trong game (menu "Việt Thoát"); 39.604 trường (bản fr còn gốc), ghi lại 181 file khớp từng mã câu; 49 font đọc/ghi trùng từng byte. Máy thử đã có bản Việt hóa sửa thẳng file `en`: app chỉ dịch 5.519 câu còn tiếng Anh (khi file đã bị sửa, câu có dấu kiểu Latin-1 như "Thoát" cũng coi là tiếng Việt) |
| **Adobe AIR / Flash** – `*translation*.xml` + `.swf` | Chung cho họ (Rusty Lake: Paradise, Hotel, Cube Escape, White Door…) | `<TRANSLATION name><ENGLISH>…` (thẻ tiếng Anh tùy game: ENGLISH/English/General; `\n` là xuống dòng) | Sửa XML tại chỗ (sao lưu), chỉ thay ô tiếng Anh. Font (`swf_font.py`): font nhúng Latin (đủ A-Z a-z, bỏ font Trung/Nhật/Hàn) thiếu chữ có dấu thì dựng thêm: chữ gốc của font + dấu lấy từ à á â ã ă của font (khoảng cách đo trên à), dấu hỏi/nặng và ơ ư đ thiếu thì lấy Noto co theo chiều cao chữ x; chen vào bảng mã tăng dần và sửa chỉ số ở DefineText/DefineFontAlignZones. Game đã có cột Vietnamese có chữ (Hotel, Cube Escape, White Door) → cờ "vi", không dịch | Rusty Lake Paradise (3): 347 câu, ghi thử "Việt …"; thêm chữ vào 3 font Alegreya/Goudy/Neucha, ảnh dựng nét kiểm tra đủ dấu. Mr. Rabbit Magic Show: bảng ở `swfs/translate_xml_*.xml`, thẻ `Master`, có sẵn tiếng Việt |
| **Northlight** – `.rmdp` + `.bin` | Chung cho họ (Control; Alan Wake 2 cùng engine, chưa thử) | `data/locale/en/string_table.bin` (khóa ASCII + UTF-16, phụ đề có mốc `[0.24-2.33]`) | Nối vào cuối `.rmdp`, sửa mục trong `.bin` (CRC32); 4 font `customer_facing*.binfnt` thêm 131 chữ (atlas 960×928 → 960×2120); font menu Akzidenz/Avant Garde/Interstate thay bằng AktivGrotesk của game | Control (3): 14.343 câu, ghi thử "Việt …", ảnh dựng từ atlas kiểm tra đủ dấu |
| **Naughty Dog** – `.psarc` (Oodle) | Chung cho họ (TLOU Part I; Part II, Uncharted cùng kiểu, chưa thử) | `text2/eng.*` (băm u64 → UTF-8) | Nén Oodle bằng thư viện của game, nối cuối gói, mượn dải khối của bảng chữ tiếng Thái (tiếng Thái tạm hiện tiếng Anh); thêm chữ Việt vào DINPro, HelveticaNeueBold, KaushanScript, svg | TLOU Part I (3): 58.769 câu (32.029 khác nhau), ghi thử "Việt …" |
| **RE Engine** – `.msg.<bản>`, `.pak` KPKA | Nhận diện | GMSG trong `natives/` hoặc gói patch | Chưa ghi | RE2, PRAGMATA: đã có bản Việt hóa cài sẵn → cờ "vi", không sửa |
| **Frostbite** – `.toc` nhị phân + `cas` (zstd) | Chung cho họ (Dead Space 2023; game Frostbite đời mới khác cùng bố cục, nén Oodle thì chưa đọc được) | Res `.../localization/...` trong `Data/Win32/loctext/en.toc` | Ghi đè tại chỗ trong cas, toc giữ nguyên; bản dịch phải nén vừa ô cũ (en 246.073 byte), không vừa thì bỏ trống câu nội bộ chỉ có ở bảng tiếng Anh; 4 font TTF giao diện (Jura, TT Supermolot Neue thường/nghiêng, Russell Square) thêm 94–103 chữ có dấu, bỏ hinting cho vừa ô; font Unitology (chữ của giáo phái) giữ nguyên | Dead Space 2023 (5): 10.678 câu (7.504 cần dịch, bỏ câu không ngôn ngữ nào khác có), đọc/đóng gói lại trùng từng byte. Cách cũ (sửa toc) làm game sập khi mở `ui.toc` (20/12/2026); cách ghi tại chỗ: người dùng xác nhận chữ "Việt …" hiện trong game (24/12/2026) |
| 4A, Isaac | — | Định dạng riêng | — | 0 câu |

IoStore (UE5): game nạp container `*_P` sau container gốc nên package cùng mã chunk trong gói vá được dùng thay. App
chép package gốc, thay FString ô tiếng Anh, sửa `CookedSerialSize`/`Offset` trong export map (thuộc tính
unversioned không có trường kích thước; dữ liệu export kết thúc bằng PACKAGE_FILE_TAG 4 byte) rồi dựng container
không nén: chunk "container header" (mã package tăng dần + mục lưu trữ chép từ container gốc + phần đuôi có độ dài),
mã container = CityHash64(tên thường, UTF-16), mã băm chunk = BLAKE3 20 byte, cây thư mục nối cuối. Kiểm chứng:
dựng lại gói Việt hóa cộng đồng của PUKEY từ chính package của nó cho ra `.utoc/.ucas/.pak` trùng từng byte.
Nếu game đã có gói Việt hóa khác tên `zzz…_P`, gói đó có thể được ưu tiên hơn gói của app.

Hai bài học khi thử trong game (PUKEY, 12/2026):
- **Cột tiếng Anh lấy theo danh sách mã ngôn ngữ ở đầu bảng** (`ja, en, zh-hans…`), không đoán theo ô "giống câu
  tiếng Anh": bảng toàn tên riêng một từ ("Hellmouth", "Change") từng bị chọn nhầm cột tiếng Ba Lan.
- **Container chỉ có file của đúng một thư mục bị game bỏ qua hoàn toàn** (không lỗi, chỉ không dùng). Thêm bất kỳ
  package nguyên bản nào ở thư mục khác là game nhận, nên `pick_filler` tự chép package nhỏ nhất ngoài thư mục đó
  (PUKEY: `Engine/Content/EngineSounds/Master.uasset`, 301 byte). Phép thử phân định: bảng của bản cộng đồng đặt
  tên gói của app → chạy; bảng đó trong gói một thư mục → không chạy; thêm một file ở thư mục khác → chạy.

---

## 12. Việc còn lại

1. **Bộ ghi tài nguyên .NET chung**: hiện JSON nhúng trong exe chỉ ghi được cho Terraria (qua Resource Pack). Cần ghi lại
   tài nguyên nhúng của assembly .NET để mọi game XNA/FNA kiểu này dùng được.
2. **Bộ chọn chữ chung cho mọi định dạng bảng** (Unity bảng dữ liệu, CSV, JSON): dùng lại quy tắc Mục 2.3 thay cho các
   bộ lọc riêng lẻ.
3. ~~Ghi gói IoStore UE5~~ (đã làm, ra chữ trong PUKEY). Còn: FText trong package IoStore vẫn ghi qua Game.locres;
   container nén (Oodle) không cần vì gói vá để không nén.
4. Thử trong game (lên mức 5): Witcher 3, DST, DAVE, Buckshot Roulette.
   - Đã xem ngày 24/12/2026: Ori and the Blind Forest bản thường (menu, tùy chọn) hiện đủ dấu nhờ `unity_ccfont.py`; chữ trong màn chơi chưa xem. Nhãn một từ (Settings, Resolution...) đọc bằng `language_labels()` trong `unity.py`: bản ghi có từ 5 ngôn ngữ liền nhau.
   - Không cần dịch, có tiếng Việt chính thức: Palworld, The Past Within, Servant of the Lake. Ori Definitive Edition đã có bản Việt hóa cài sẵn. Kiểm tra điều này trước khi ghi thử.
5. Font: độ dày nét (vifont `unit`) lấy nhỏ nhất giữa dấu chấm và bề ngang thân chữ l/I ở giữa thân (TalkFont của
   Dark Souls có chấm tròn to gấp đôi nét, tính theo chấm thì dấu nặng, móc ư lệch xa). Móc ư/ơ dựng từ nháy cong `’` trước, nhô ra ngoài mép phải chữ (dán đè vào nét thì
   nhìn như chữ không dấu, thấy rõ ở font serif Cardo của Hades II). Font điểm ảnh rất nhỏ vẫn khó thấy móc.
   BmFont Stardew đang dùng nét mảnh của font hội thoại (chữ gốc SpriteText là nét đậm); dấu nặng ở font to của
   Terraria hơi xa chữ.
6. Phần dịch: chuỗi bị game ghép từ nhiều mảnh (ví dụ "Day 19 of Spring") cần dịch theo ngữ cảnh ghép.
7. Frostbite (Dead Space 2023): sửa toc thì game sập khi mở (nhiều khả năng do chữ ký RSA), nên chuyển sang ghi đè tại
   chỗ trong cas (Mục 11), đã ra chữ trong game. Còn lại: chưa thử với bản dịch thật (độ dài phải nén vừa ô cũ). Game Frostbite nén Oodle chưa đọc được. Nhóm 0 câu:
   bộ ghi RE Engine (gói patch KPKA không mã hóa, mã băm murmur3 tên file). Bỏ qua Isaac: nhà phát triển yêu cầu không công bố cách mở gói
   `.a` (resources/packed/readme.txt), mà repo của app là công khai.
8. Dark Souls Remastered: game chỉ vẽ mã có sẵn trong font gốc và lấy ảnh chữ ở ô cũ (chỉ đọc khoảng cách chữ từ
   CCM): thêm mã mới thì bị bỏ qua, đổi vị trí ảnh thì vẫn ra hình cũ. Cách làm: chữ Việt font thiếu đổi sang mã ký hiệu
   chữ game không dùng (bảng `font/english/gamevietsub-vi-map.json`), vẽ đè chữ Việt đúng ô ảnh của mã đó (chọn ô đủ
   rộng). Thử trong game (12/2026): chữ vẽ vào font/english vẫn không hiện, mã thay ra đúng hình gốc của
   **font/japanese**: DSR vẽ chữ tiếng Anh bằng font/japanese. Vì vậy app vẽ vào font của **mọi** thư mục
   `font/<ngôn ngữ>`, mã thay phải có trong mọi font và không có trong chữ của **mọi** ngôn ngữ (msg/*), chữ font nào đó
   có sẵn (À, é…) cũng được chép sang ô mã thay. Bảng `fonts` trong file map ghi theo đường dẫn `japanese/DSFont24.ccm.dcx`.
   Bản Việt hóa có sẵn trên máy thử dùng cách khác: thay chữ có dấu bằng ký tự có sẵn trong font gốc (≡ ∵ Я 㜁 ①…)
   rồi vẽ lại hình các ký tự đó; app nhận ra kiểu này (ký tự lạ kẹp giữa chữ Latin trong một từ) và coi là đã dịch.

---

## 13. Lệnh hay dùng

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
