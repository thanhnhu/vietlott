import pytest

from vietlott.crawler.products.keno import ProductKeno
from vietlott.crawler.products.power645 import ProductPower645
from vietlott.crawler.products.power655 import ProductPower655
from vietlott.crawler.requests_helper.fetch import fetch_wrapper

HTML = """
<div class="mg-kq__table"><table>
<thead><tr><th>Kỳ QSMT</th><th>Ngày QSMT</th><th>Kết quả</th></tr></thead>
<tbody><tr>
<th scope="row"><span>Kỳ QSMT: </span>#01442</th>
<td>Thứ 7<span>, </span><br><span>Ngày</span> 26.12.2026</td>
<td><span class="mg-balls"><span class="mg-ball">07</span><span class="mg-ball">20</span><span class="mg-ball">21</span>
<span class="mg-ball">44</span><span class="mg-ball">45</span><span class="mg-ball">51</span>
<i class="mg-balls__sep"></i><span class="mg-ball mg-ball--sp">46</span></span></td>
</tr></tbody></table></div>
"""
TASK_DATA = {"params": {"page": 1}, "body": {"PageIndex": 0}}


def test_process_result():
    rows = ProductPower655().process_result({}, {}, HTML, TASK_DATA)
    assert len(rows) == 1
    rows[0].pop("process_time")
    assert rows[0] == {"date": "2026-12-26", "id": "01442", "result": [7, 20, 21, 44, 45, 51, 46], "page": 0}


def test_process_result_keno():
    numbers = [3, 5, 8, 12, 16, 18, 27, 29, 34, 37, 38, 39, 42, 49, 52, 53, 55, 56, 72, 73]
    balls = "".join(f'<span class="kn-ball">{n:02}</span>' for n in numbers)
    html = f"""<table><tr><th>#0308297</th><td>Thứ 3<br />Ngày 29.12.2026 - 14:48</td>
    <td><div class="kn-kq__balls">{balls}</div></td></tr></table>"""
    assert ProductKeno().process_result({}, {}, html, TASK_DATA) == [
        {
            "date": "2026-12-29",
            "id": "#0308297",
            "result": numbers,
            "big_small": "Draw",
            "odd_even": "Small (12)",
            "page": 0,
        }
    ]


@pytest.mark.parametrize("product_cls", [ProductPower655, ProductPower645, ProductKeno])
def test_process_result_layout_changed(product_cls):
    with pytest.raises(ValueError):
        product_cls().process_result({}, {}, "<html></html>", TASK_DATA)


@pytest.mark.parametrize("product_cls, size", [(ProductPower655, 7), (ProductPower645, 6), (ProductKeno, 20)])
def test_fetch(product_cls, size):
    product = product_cls()
    fn_fetch = fetch_wrapper(
        product.url,
        product.request_headers,
        product.org_params,
        product.org_body,
        product.process_result,
        product.cookies,
        method=product.http_method,
    )
    resp = fn_fetch([{"task_id": "1", "task_data": TASK_DATA}])

    assert len(resp) == 1, "some task fail"
    assert len(resp[0]) > 0
    assert all(len(row["result"]) == size for row in resp[0])
