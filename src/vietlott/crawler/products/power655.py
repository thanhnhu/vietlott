import math
import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Optional, List, Dict

import cattrs
import pandas as pd
from bs4 import BeautifulSoup
from loguru import logger

from vietlott.config.products import ProductConfig
from vietlott.crawler import collections_helper
from vietlott.crawler.products.base import BaseProduct
from vietlott.crawler.requests_helper import config as requests_config, fetch


class ProductPower655(BaseProduct):
    name = "power_655"
    url = "https://vietlott.vn/vi/san-pham/power-6-55/ket-qua.html"
    http_method = "GET"
    request_headers = requests_config.html_headers
    page_to_run = 1  # roll every 2 days

    stored_data_dtype = {
        "date": str,
        "id": str,
        "result": "list",
        "page": int,
        "process_time": str,
    }

    org_body = {}
    org_params = {}

    product_config: Optional[ProductConfig] = None

    def __init__(self):
        super(ProductPower655, self).__init__()

    def process_result(self, params, body, html, task_data) -> List[Dict]:
        """
        process 645/655 result page
        :param params:
        :param body:
        :param html: html text of the result page
        :param task_data:
        :return: list of dict data {date, id, result, page, process_time}
        """
        table = BeautifulSoup(html, "lxml").select_one(".mg-kq__table table")
        if table is None:
            raise ValueError("result table not found, layout changed?")
        data = []
        for tr in table.select("tbody tr"):
            # 1st cell: 'Kỳ QSMT: #01442', 2nd cell: 'Thứ 7, Ngày 26.12.2026'
            draw_id = re.search(r"#(\d+)", tr.find("th").text).group(1)
            draw_date = re.search(r"\d{2}\.\d{2}\.\d{4}", tr.find("td").text).group()
            data.append(
                {
                    "date": datetime.strptime(draw_date, "%d.%m.%Y").strftime("%Y-%m-%d"),
                    "id": draw_id,
                    # last number of 655 is the special one
                    "result": [int(ball.text) for ball in tr.select(".mg-ball")],
                    "page": task_data["body"]["PageIndex"],
                    "process_time": datetime.now().isoformat(),
                }
            )
        return data

    def crawl(self, run_date_str: str, index_from: int = 0, index_to: int = 1):
        """
        spawn multiple worker to get data from vietlott
        each worker craw a list of dates

        crawl from [index_from, index_to)
        :param product_config:
        :param index_from: latest page we want to crawl, default = 0 (1 page)
        :param index_to: the earliest page we want to crawl, default = 1 (1 page)
            if null then using default index_to in product's config
        """
        if index_to is None:
            index_to = self.product_config.default_index_to

        if index_to == index_from:
            index_to += 1

        pool = ThreadPoolExecutor(self.product_config.num_thread)
        page_per_task = math.ceil((index_to - index_from) / self.product_config.num_thread)
        tasks = collections_helper.chunks_iter(
            [
                {
                    "task_id": i,
                    "task_data": {
                        # PageIndex is 0-based, while page on the website is 1-based
                        "params": {"page": i + 1} if self.http_method == "GET" else {},
                        "body": {"PageIndex": i},
                        "run_date_str": run_date_str,
                    },
                }
                for i in range(index_from, index_to + 1)
            ],
            page_per_task,
        )

        logger.info(
            f"there are {index_to - index_from} pages, from {index_from}->{index_to}, {page_per_task} page per task"
        )
        fetch_fn = fetch.fetch_wrapper(
            self.url,
            self.request_headers,
            self.org_params,
            cattrs.unstructure(self.org_body),
            self.process_result,
            self.cookies,
            method=self.http_method,
        )

        results = pool.map(fetch_fn, tasks)

        # flatten results, as it is 3 level deep
        date_dict = defaultdict(list)
        for l1 in results:
            for l2 in l1:
                for row in l2:
                    date_dict[row["date"]].append(row)

        list_data = []
        for date, date_items in date_dict.items():
            list_data += date_items
        if len(list_data) == 0:
            logger.info("No results")
            return
        df_crawled = pd.DataFrame(list_data).drop_duplicates(subset="id")
        logger.info(
            f'crawled data date: min={df_crawled["date"].min()}, max={df_crawled["date"].max()}'
            + f' id min={df_crawled["id"].min()}, max={df_crawled["id"].max()}'
            + f", records={len(df_crawled)}"
        )

        # store data
        current_data_count = 0
        if self.product_config.raw_path.exists():
            current_data = pd.read_json(self.product_config.raw_path, lines=True, dtype=self.stored_data_dtype)
            logger.info(
                f'current data date min={current_data["date"].min()}, max={current_data["date"].max()}'
                + f' id min={current_data["id"].min()}, max={current_data["id"].max()}'
                + f", records={len(current_data)}"
            )
            current_data_count = len(current_data)
            df_take = df_crawled[~df_crawled["id"].isin(current_data["id"])]
            df_final = pd.concat([current_data, df_take], axis="rows")
        else:
            df_final = df_crawled
        df_final = df_final.sort_values(by=["date", "id"])

        logger.info(
            f'final data min_date={df_final["date"].min()}, max_date={df_final["date"].max()}'
            + f", records={current_data_count}->{len(df_final)}, diff:{len(df_final)-current_data_count}"
        )
        df_final.to_json(self.product_config.raw_path.absolute(), orient="records", lines=True)
        logger.info(f"wrote to file {self.product_config.raw_path.absolute()}")
