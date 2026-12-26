# GameVietsub – Việt hóa game Steam bằng Claude

App máy tính (Windows) dạng launcher: chọn game trong thư viện Steam, app tự nhận diện engine, tìm file chứa
chữ và font, dịch sang tiếng Việt bằng Claude API rồi ghi lại vào game. Bản gốc luôn được sao lưu và có thể
khôi phục bằng một nút bấm.

> Bản dịch dùng cho cá nhân. Đừng phát tán lại file của game (kể cả file đã Việt hóa): việc đó có thể vi phạm
> điều khoản của nhà phát hành. Game có chống gian lận (EasyAntiCheat, BattlEye) có thể không chạy hoặc
> khóa tài khoản online khi file bị sửa.

## 1. Cài đặt

Cần Windows 10/11 và Python 3.10 trở lên (tải ở python.org, khi cài nhớ tick "Add python.exe to PATH").

- Cách nhanh: bấm đúp `run.bat`. Lần đầu nó tạo môi trường ảo `.venv` và cài thư viện, các lần sau mở thẳng app.
- Muốn có file .exe để dùng trên máy không cài Python: bấm đúp `build_exe.bat`, kết quả nằm ở
  `dist\GameVietsub\GameVietsub.exe`.
- Dùng dòng lệnh: `pip install -r requirements.txt` rồi `python run_app.py` (giao diện) hoặc
  `python -m vietsub --help`.

## 2. Nhập API key

App gọi Claude API, tính phí theo số token trên tài khoản Claude Console của bạn (tách biệt với gói claude.ai).

1. Vào https://platform.claude.com, đăng nhập, nạp tiền và tạo API key (dạng `sk-ant-...`).
2. Mở app, bấm **Cài đặt**, dán key vào ô **Claude API key**, bấm Lưu.

Thay vì lưu key trong app, bạn có thể đặt biến môi trường `ANTHROPIC_API_KEY` hoặc đăng nhập bằng
`ant auth login` (Anthropic CLI); khi ô key để trống app sẽ dùng các cách này. Key lưu trong app nằm ở
`%APPDATA%\GameVietsub\config.json` dưới dạng chữ thường, đừng chia sẻ file đó.

## 3. Dùng app

1. Bấm vào ảnh bìa của game trong tab Trò chơi. App tự đồng bộ với thư viện Steam của tài khoản đang đăng nhập trên máy: hiện tên
   tài khoản, xếp game chơi gần đây lên đầu, đánh dấu game Steam đang tải hoặc cập nhật, và tự làm mới khi
   bạn cài hay gỡ game trong Steam. App chỉ đọc file cấu hình Steam trên máy (`libraryfolders.vdf`,
   `appmanifest_*.acf`, `loginusers.vdf`, `localconfig.vdf`), không cần mật khẩu Steam và không gửi gì đi.
   Game không có trên Steam: bấm **Thêm game thủ công** và chọn thư mục cài.
2. **Quét game**: xem engine, số chuỗi, số file và font thiếu chữ tiếng Việt.
3. (Tùy chọn) **Thuật ngữ...**: nhập tên riêng/thuật ngữ cố định, mỗi dòng `Nguồn = Bản dịch`.
4. **Ước tính và Việt hóa**: app báo số chuỗi, số token và chi phí ước tính trước khi tốn đồng nào. Bấm Yes
   để dịch. App dừng khi chạm **trần chi phí** đặt trong Cài đặt.
5. Nếu font thiếu dấu: bấm **Thay font...** và chọn một font tiếng Việt (vd. `C:\Windows\Fonts\arial.ttf`),
   hoặc bật **Bỏ dấu tiếng Việt** trong Cài đặt rồi chạy lại (không tốn thêm phí vì bản dịch đã nằm trong
   bộ nhớ dịch).
6. **Khôi phục bản gốc** trả lại toàn bộ file đã sửa. Steam "Verify integrity of game files" cũng làm được
   việc này. Khi game cập nhật, Steam có thể ghi đè bản dịch: chỉ cần bấm Việt hóa lại, gần như miễn phí.

## 4. Engine hỗ trợ

| Engine | Làm được | Chưa làm được |
|---|---|---|
| Ren'Py | Lời thoại, lựa chọn, chuỗi giao diện trong file `.rpy`; tự xóa `.rpyc` để game biên dịch lại | Game chỉ có `.rpa`/`.rpyc`: cần giải nén bằng unrpa + unrpyc trước |
| RPG Maker MV/MZ | `data/*.json`: hội thoại (gộp các dòng 401 thành một đoạn), lựa chọn, vật phẩm, kỹ năng, trạng thái, nhân vật, menu hệ thống; thay font trong `fonts/` | Game đóng gói bằng Enigma (chỉ có 1 file exe); plugin tự viết chuỗi trong file `.js` |
| Unity | File chữ rời trong `StreamingAssets`; TextAsset dạng JSON/CSV/XML/PO trong `.assets`/bundle qua UnityPy (tự đọc phiên bản Unity khi bundle bị xóa thông tin này); **TextAsset mã hóa AES (ECB/CBC, base64): khóa tự tìm trong code game** (DLL Mono hoặc `global-metadata.dat` IL2CPP), ghi lại đúng kiểu mã hóa; I2 Localization khi asset có typetree. Đã thử: Hollow Knight, Silksong | Font TextMeshPro (dùng "Bỏ dấu"); chuỗi viết cứng trong code; chữ trong MonoBehaviour riêng của từng game; bundle tên băm phải quét toàn bộ |
| Unreal Engine | File `.locres` rời, hoặc **đọc thẳng trong `.pak`** (v3–v12, kể cả index UE5) không cần công cụ ngoài; nén Zlib/Gzip, Oodle (mượn `oo2core_*_win64.dll` của game hoặc game khác đã cài). Bản dịch ghi vào gói vá `zz_GameVietsub_P.pak`. Đã thử: Palworld, Lords of the Fallen, Subnautica 2 | `.pak` mã hóa AES (chưa tự tìm được khóa, vd. Lies of P); chữ trong DataTable/StringTable `.uasset` (vd. Palworld); font trong pak |
| Larian (Baldur's Gate 3, DOS2) | Gói `.pak` LSPK v15–18 (LZ4/zlib), file `Localization/English.pak` → `.loca`; ghi lại bằng cách dựng lại gói | Gói chia nhiều phần (`_1.pak`) |
| Supergiant (Hades, Hades II) | File `.sjson` trong `Content/Game/Text/en` | |
| Godot | File `.csv`/`.po` rời (dự án đã giải nén) | Dữ liệu trong `.pck`: giải nén bằng GDRE Tools trước |
| SQLite (`.db`, `.sqlite`, `.bytes`) | Bảng mã câu → nội dung (vd. `MultiText(Id, Content)`), mỗi ngôn ngữ một file, một cột hoặc một dòng; sửa cột tiếng Anh tại chỗ (có sao lưu) | File mã hóa (SQLCipher); file nằm trong gói `.pak` mã hóa |
| Khác | File rời JSON, CSV/TSV, XML, PO, INI/properties có tên gợi ý ngôn ngữ (`lang`, `localization`, `en`, `strings`...) | GameMaker (`data.win`), Kirikiri (`.xp3`), RPG Maker XP/VX/VX Ace |

**Chỉ dịch từ tiếng Anh:** app bỏ qua file/thư mục/thẻ XML/cột CSV của ngôn ngữ khác (French.json, `DE_...`,
`<GERMAN>`, `zh-CN/`...) và chuỗi viết bằng chữ không phải Latin. Nếu game đã có sẵn tiếng Việt (file `Vietnamese.json`,
thẻ `<Vietnamese>`) hoặc file "tiếng Anh" đã chứa tiếng Việt (đã cài bản Việt hóa), app báo trước khi dịch.

**Bảng tiếng Việt khi chọn game:** app tra trên cửa hàng Steam xem game có sẵn tiếng Việt chính thức không, và tra
danh sách công khai của các nhóm Cánh Cụt Team, The Red Team, Mê Việt Hóa, Tổ Mèo Cam (khớp theo mã game Steam
khi nhóm ghi rõ, nếu không thì theo tên). Bảng ghi: Steam có sẵn / có bản miễn phí (nhóm nào) / chỉ có bản trả phí /
chưa có; có ô lọc theo từng loại. App chỉ mở trang của nhóm, không tải hộ hay phát tán lại bản dịch.
Nút **Kiểm tra file Việt hóa...** quét file tải về: độ uy tín của link nguồn, Windows Defender, nội dung file .zip
(file giả dạng, script nguy hiểm, đường dẫn ra ngoài thư mục), chữ ký số của .exe và (tùy chọn, cần key) VirusTotal.

App không thể đảm bảo dịch được "mọi game": mỗi engine/hãng có thể dùng định dạng hoặc cách mã hóa riêng.
Bộ giải mã được chia theo engine (`vietsub/formats/`, `vietsub/crypto.py`) để thêm định dạng mới mà không đụng phần khác.

## 5. Cách app giữ chi phí thấp

- **Lọc trùng**: mỗi chuỗi giống nhau chỉ dịch một lần (menu, tên vật phẩm lặp lại rất nhiều).
- **Bộ nhớ dịch** (`%APPDATA%\GameVietsub\translation_memory.sqlite`): chuỗi đã dịch không bao giờ tính tiền
  lại, kể cả khi chạy lại sau khi game cập nhật hay bị dừng giữa chừng. Chuỗi giao diện ngắn ("OK", "Cancel")
  dùng chung giữa các game.
- **Chia model**: chuỗi ngắn (menu, nút, tên) dùng Claude Haiku 5.5 rẻ nhất; lời thoại và mô tả dùng model
  mạnh hơn. Ba gói trong Cài đặt:
  - *Chất lượng* (mặc định): Haiku 5.5 + Opus 5.5 ở mức suy nghĩ thấp.
  - *Cân bằng*: Haiku 5.5 + Sonnet 5.5 (rẻ bằng nửa Opus cho phần lời thoại).
  - *Tiết kiệm tối đa*: tất cả dùng Haiku 5.5.
- **Gửi theo lô** (tối đa 60 chuỗi / 6.000 ký tự mỗi lần gọi) và **prompt caching**: phần hướng dẫn dịch,
  thông tin game và thuật ngữ được cache nên từ lô thứ hai chỉ trả khoảng 5% giá cho phần này.
- **Tắt hoặc giảm "suy nghĩ"** của model (token suy nghĩ cũng tính tiền).
- **Ước tính trước khi dịch** và **trần chi phí** cho mỗi lần chạy: app giữ chỗ chi phí ước tính trước mỗi
  lô và dừng trước khi vượt trần.
- **Batch API** (tùy chọn): rẻ hơn 50%, đổi lại có thể chờ tới 24 giờ.

Giá tham khảo (USD / 1 triệu token, tháng 11/2026): Haiku 5.5 vào 0,10 / ra 0,50; Sonnet 5.5 vào 2 / ra 10;
Opus 5.5 vào 4 / ra 20. Ước tính là gần đúng; con số thật hiện trong nhật ký sau từng lô.

## 6. Chất lượng bản dịch

- Biến, thẻ định dạng và mã điều khiển (`{0}`, `%s`, `%1`, `<color=red>`, `[player]`, `\N[1]`, `{i}`...)
  được thay bằng ký hiệu khóa trước khi gửi. Bản dịch làm mất hay thừa ký hiệu sẽ được dịch lại một lần;
  vẫn lỗi thì giữ nguyên tiếng Anh để không làm hỏng game.
- Prompt hướng dẫn chọn đại từ xưng hô theo nhân vật, giữ số dòng trong hộp thoại, dùng thuật ngữ quen thuộc
  cho giao diện; thể loại và mô tả game được lấy từ cửa hàng Steam để chọn giọng văn.
- Model dịch có thể từ chối một số nội dung; khi đó app tự chuyển sang model dự phòng (có thể tắt trong
  Cài đặt), nếu vẫn bị từ chối thì giữ nguyên câu gốc.

## 7. Dòng lệnh

```
python -m vietsub list
python -m vietsub scan "Tên game hoặc appid hoặc thư mục"
python -m vietsub estimate "Tên game"
python -m vietsub translate "Tên game" --budget 1.5 [--batch] [--yes]
python -m vietsub restore "Tên game"
```

## 8. Dữ liệu của app

Tất cả nằm trong `%APPDATA%\GameVietsub\`: `config.json` (cài đặt), `translation_memory.sqlite`
(bộ nhớ dịch), `glossary\` (thuật ngữ từng game), `backups\` (bản gốc), `tools\` (công cụ phụ như repak.exe).

Cập nhật app chỉ thay mã app trong thư mục cài app, không bao giờ động tới thư mục trên, nên cài đặt,
API key, bộ nhớ dịch và bản sao lưu được giữ nguyên.

## 9. Cập nhật app

Bấm **Cập nhật app** (hoặc để app tự kiểm tra lúc mở, bật/tắt trong Cài đặt). App đọc bản phát hành mới nhất
trên GitHub, tải file, kiểm tra mã SHA-256, rồi:

- Bản chạy bằng `run.bat`: thay mã nguồn, cài thêm thư viện nếu bản mới cần, rồi mở lại app.
- Bản `.exe`: đóng app, chép bản mới vào thư mục cài và tự mở lại.

App chỉ tải từ github.com qua HTTPS, và hủy cập nhật nếu file không khớp mã kiểm tra.

### Dành cho người phát hành bản mới

1. Đặt số phiên bản mới trong `vietsub/__init__.py` (vd. `0.2.0`).
2. Commit rồi đẩy tag cùng số: `git tag v0.2.0` và `git push origin main v0.2.0`.
3. GitHub Actions (`.github/workflows/release.yml`) chạy kiểm thử, build `.exe`, rồi tạo bản phát hành gồm
   `GameVietsub-windows.zip`, `GameVietsub-src.zip` và `SHA256SUMS.txt`. Workflow tự ghi tên kho vào
   `vietsub/update_source.py` của bản phát hành, nên mọi bản tải từ đây đều biết nơi kiểm tra cập nhật.
4. Kho phải để **công khai** thì app của người dùng mới đọc được bản phát hành mà không cần token.

Kho chỉ chứa mã app. `.gitignore` chặn môi trường ảo, file build và mọi loại dữ liệu người dùng (cài đặt,
API key, bộ nhớ dịch, bản sao lưu, file game).

## 10. Kiểm thử

`pip install -r requirements-dev.txt` rồi `python -m pytest`. Bộ test dùng file mẫu cho từng định dạng và một
bộ dịch giả lập, nên không tốn phí API.

## Cấu trúc mã nguồn

```
run_app.py              mở giao diện
gui/app.py              giao diện Qt (danh sách game, cài đặt, xác nhận chi phí, thay font, khôi phục)
gui/grid.py              lưới ảnh bìa game
gui/chrome.py            nền sao, thanh menu trên cùng, cửa sổ không viền
vietsub/steam.py        tìm Steam, tài khoản đang đăng nhập, thư viện, game đã cài, thể loại trên cửa hàng
vietsub/updater.py      kiểm tra, tải và cài bản mới từ GitHub Releases
vietsub/update_source.py kho GitHub dùng để cập nhật
scripts/make_release.py đóng gói bản phát hành (dùng trong GitHub Actions)
vietsub/detect.py       nhận diện engine và file chứa chữ
vietsub/formats/        đọc/ghi từng định dạng (generic, renpy, rpgmaker, unity, unreal)
vietsub/placeholders.py khóa biến/thẻ trước khi dịch
vietsub/translator.py   gọi Claude API (lô, cache, structured output, Batch API)
vietsub/tm.py           bộ nhớ dịch SQLite
vietsub/cost.py         bảng giá, ước tính, trần chi phí
vietsub/backup.py       sao lưu và khôi phục
vietsub/fonts.py        kiểm tra và thay font
vietsub/pipeline.py     ghép toàn bộ quy trình
```
