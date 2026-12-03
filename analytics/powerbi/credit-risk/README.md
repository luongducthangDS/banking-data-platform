# CreditRisk · Phân tích rủi ro khoản vay bằng Power BI

**682 khoản vay Berka · 1.056.320 giao dịch nguồn · 3 trang phân tích Power BI và 1 trang đối soát · 12/12 kịch bản DAX khớp SQL**

Lãi phạt trước ngày cấp vay có đi kèm tỷ lệ trạng thái xấu cao hơn không? Báo cáo so sánh hai nhóm và kiểm tra xem kết quả thay đổi thế nào khi chỉ xét các khoản đã kết thúc.

## Xem nhanh báo cáo

| Danh mục | Tín hiệu trước cấp | Ưu tiên rà soát |
|---|---|---|
| [![KPI và biểu đồ danh mục](screenshots/01-danh-muc.png)](screenshots/01-danh-muc.png) | [![Phân tích lãi phạt theo nhóm](screenshots/02-tin-hieu.png)](screenshots/02-tin-hieu.png) | [![Khoản còn hiệu lực và tiền gốc nhóm có nợ](screenshots/uu-tien-ra-soat.png)](screenshots/uu-tien-ra-soat.png) |
| Đọc quy mô và tỷ lệ theo năm cấp, vòng đời và nhóm tiền gốc. | So số đếm, tỷ lệ và chênh lệch với nền trong cùng phạm vi lọc. | Chọn nhóm cần rà theo số khoản còn hiệu lực có nợ và tiền gốc cấp ban đầu. |

[Ảnh trang Đối soát SQL và DAX](screenshots/03-doi-soat.png) · [Kết quả 12 kịch bản chạy trên Power BI Desktop](desktop-qa.json)

## Kết quả đã kiểm tra trong Power BI Desktop

| Kịch bản | Khoản vay | Trạng thái xấu | Tỷ lệ hiển thị |
|---|---:|---:|---:|
| Toàn danh mục | 682 | 76 | 11,1% |
| Có ghi nhận lãi phạt trước cấp | 29 | 26 | 89,7% |
| Không ghi nhận lãi phạt trước cấp | 653 | 50 | 7,7% |
| Năm cấp 1996 và đã kết thúc | 35 | 6 | 17,1% |
| Đã kết thúc và có lãi phạt trước cấp | 8 | 7 | Để trống vì mẫu dưới 10 |
| Năm cấp 1993 và còn hiệu lực | 0 | 0 | Để trống vì mẫu rỗng |
| Còn hiệu lực | 448 | 45 | 10,0% |
| Còn hiệu lực và có lãi phạt trước cấp | 21 | 19 | 90,5% |
| Còn hiệu lực và không ghi nhận lãi phạt | 427 | 26 | 6,1% |
| Còn hiệu lực và tiền gốc từ 300 nghìn CZK | 79 | 16 | 20,3% |

**12/12 kịch bản khớp sau khi refresh toàn bộ mô hình.** Truy vấn riêng cho trang rà soát khớp SQL ở cả 7 lát cắt theo toàn danh mục còn hiệu lực, tín hiệu lãi phạt và nhóm tiền gốc. [Kết quả SQL đầy đủ](validation.json) · [Truy vấn kiểm tra DAX](expected-checks.dax) · [Truy vấn riêng trang rà soát](review-checks.dax) · [Ảnh lọc năm và vòng đời](screenshots/04-loc-nam-va-vong-doi.png) · [Ảnh lọc mẫu nhỏ](screenshots/05-loc-mau-nho.png)

Mức 89,7% đáng để điều tra thêm. Khi giới hạn vào các khoản đã kết thúc, nhóm có lãi phạt chỉ còn 8 khoản. Báo cáo giữ số đếm và ẩn tỷ lệ của nhóm này. Trạng thái xấu gồm **B** (đã kết thúc và chưa trả hết) hoặc **D** (còn hiệu lực và có nợ). Các khoản có thời gian quan sát khác nhau nên dùng kết quả để đặt giả thuyết phân tích tiếp.

Trong 448 khoản còn hiệu lực tại thời điểm chốt, 45 khoản thuộc loại D. Nhóm từ 300 nghìn CZK có 16 khoản loại D, chiếm **55,8% tiền gốc cấp ban đầu của các khoản loại D**. Nhóm có lãi phạt trước cấp có tỷ lệ loại D cao hơn (19/21 so với 26/427), nên có thể mở điều tra từ nhóm này và xem quy mô tiền gốc để phân bổ nguồn lực. Tiền gốc là số tiền cấp ban đầu và dữ liệu không cung cấp dư nợ tại thời điểm chốt.

## Quy trình phân tích

1. **SQL** xác định tín hiệu từ giao dịch phát sinh trước ngày cấp vay. Cấp dữ liệu khi đối soát là một dòng cho mỗi khoản vay. [Xem SQL](extract.sql)
2. **Power Query và mô hình sao** nạp số khoản và tổng tiền gốc theo tổ hợp năm cấp, nhóm tiền gốc, tín hiệu và trạng thái. Fact tổng hợp liên kết với bốn dimension một chiều. [Xem mô hình](CreditRisk.SemanticModel/definition)
3. **DAX** tính tỷ lệ theo số khoản trong phạm vi lọc. Tỷ lệ nền giữ năm, vòng đời và quy mô khoản vay, đồng thời bỏ bộ lọc chiều lãi phạt. Bảng kiểm tra độc lập áp từng tổ hợp lọc rồi so kết quả DAX với SQL.

## Mở báo cáo

1. Tải hoặc clone [repo Banking Data Platform](https://github.com/luongducthangDS/banking-data-platform). Giữ [CreditRisk.pbip](CreditRisk.pbip), `CreditRisk.Report` và `CreditRisk.SemanticModel` cạnh nhau.
2. Mở `CreditRisk.pbip` bằng Power BI Desktop và chọn **Refresh**. Dữ liệu tổng hợp được nhúng trong project. Không cần kết nối cơ sở dữ liệu hay cấu hình đường dẫn máy.
3. Tái tạo từ dữ liệu nguồn bằng `python scripts/download_data.py` ở thư mục gốc, rồi chạy `python analytics/powerbi/credit-risk/build.py` với DuckDB. [Nguồn Berka / PKDD’99](https://relational.fel.cvut.cz/dataset/Financial)
