import re
from datetime import datetime
from typing import Dict, List

from bs4 import BeautifulSoup

from vietlott.crawler.products.power655 import ProductPower655


def _label(count: int, name_high: str, name_low: str) -> str:
    """label of a 20-number draw, e.g. count=12 even numbers -> 'Even (12)', count=8 -> 'Odd (12)'"""
    if count == 10:
        return "Draw"
    return f"{name_high} ({count})" if count > 10 else f"{name_low} ({20 - count})"


class ProductKeno(ProductPower655):
    name = "keno"
    url = "https://vietlott.vn/vi/san-pham/keno/ket-qua.html"

    def process_result(self, params, body, html, task_data) -> List[Dict]:
        """
        process keno result page
        :return: list of dict data {date, id, result, big_small, odd_even, page}
        """
        rows = BeautifulSoup(html, "lxml").select("tr:has(.kn-kq__balls)")
        if not rows:
            raise ValueError("result table not found, layout changed?")
        data = []
        for tr in rows:
            # 1st cell: '#0308297', 2nd cell: 'Thứ 3 Ngày 29.12.2026 - 14:48'
            draw_date = re.search(r"\d{2}\.\d{2}\.\d{4}", tr.find("td").text).group()
            result = [int(ball.text) for ball in tr.select(".kn-ball")]
            data.append(
                {
                    "date": datetime.strptime(draw_date, "%d.%m.%Y").strftime("%Y-%m-%d"),
                    "id": tr.find("th").text.strip(),
                    "result": result,
                    # these 2 names are swapped, keep it that way to be consistent with the stored data
                    "big_small": _label(sum(n % 2 == 0 for n in result), "Even", "Odd"),
                    "odd_even": _label(sum(n > 40 for n in result), "Great", "Small"),
                    "page": task_data["body"]["PageIndex"],
                }
            )
        return data
