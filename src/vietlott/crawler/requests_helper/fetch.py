"""
fetch data utilities
"""

import re
from typing import Callable, Optional, Tuple

import requests
# from requests.exceptions import ProxyError, ReadTimeout, ConnectionError
# import urllib3
# from urllib3.exceptions import SSLError, InsecureRequestWarning, ConnectTimeoutError, NewConnectionError, ReadTimeoutError, MaxRetryError, TimeoutError, ConnectionError
# urllib3.disable_warnings(ConnectTimeoutError)
# urllib3.disable_warnings(NewConnectionError)

import pandas as pd
from io import StringIO

from vietlott.crawler.requests_helper.config import TIMEOUT

from loguru import logger

import threading


bad_proxies = set()
lock = threading.Lock()

_proxies_cache = None
_proxies_lock = threading.Lock()


def get_vietlott_cookie() -> Tuple[str, dict]:
    res = requests.get("https://vietlott.vn/ajaxpro/", timeout=TIMEOUT)
    res.raise_for_status()
    match = re.search(r'document.cookie="(.*?)"', res.text)
    if match is None:
        raise ValueError(f"cookie is None, text={res.text}")
    cookie = match.group(1)
    cookies = {cookie.split("=")[0]: cookie.split("=")[1]}
    return cookie, cookies


def fetch_wrapper(
    url: str,
    headers: Optional[dict],
    org_params: Optional[dict],
    org_body: dict,
    process_result_fn: Callable,
    cookies: dict,
    method: str = "POST",
):
    """
    return a fn to fetch data for a set of params and body
    method=POST: send body as json, process_result_fn receives the parsed json
    method=GET: only send params, process_result_fn receives the html text
    """

    def fetch(tasks):
        """
        perform fetching on multiple requests
        replace: org_params, org_body
        :param tasks: list of dict(task_id, task_data{params, body})
        :return:
        """
        tasks_str = ",".join(str(t["task_id"]) for t in tasks)
        logger.debug(f"worker start, tasks_ids={tasks_str}")
        _headers = headers.copy()
        # using proxy to avoid ban github ip
        proxies = get_proxies()
        # print(proxies)

        results = []
        for task in tasks:
            task_id, task_data = task["task_id"], task["task_data"]
            params = org_params.copy()
            body = org_body.copy()

            params.update(task_data["params"])
            body.update(task_data["body"])

            for index, row in proxies.iterrows():
                str_proxy = f"{row['IP Address']}:{row['Port']}"
                if str_proxy in bad_proxies:
                    continue
                # print(f"proxy: {str_proxy}")

                proxy_url = f"{row['Scheme']}://{str_proxy}"
                proxy = {"http": proxy_url, "https": proxy_url}

                try:
                    res = requests.request(
                        method,
                        url,
                        json=body if method == "POST" else None,
                        params=params,
                        headers=_headers,
                        cookies=cookies,
                        timeout=TIMEOUT,
                        proxies=proxy
                    )

                    if not res.ok:
                        banned_message = "You are unable to access"
                        if banned_message in res.text:
                            logger.error(
                                # f"req failed, args={task_data}, code={res.status_code}, headers={_headers}, params={params}, body={body}, res={res.text}, text={res.text[:200]}"
                                f"req failed, args={task_data}, code={res.status_code}, proxy={str_proxy}, res='Banned IP!!!'"
                            )
                        else:
                            logger.error(
                                # f"req failed, args={task_data}, code={res.status_code}, headers={_headers}, params={params}, body={body}, res={res.text}, text={res.text[:200]}"
                                f"req failed, args={task_data}, code={res.status_code}, proxy={str_proxy}, res={res.text[:200]}"
                            )
                        add_to_bad_list(str_proxy)
                        continue
                    try:
                        result = process_result_fn(
                            params, body, res.json() if method == "POST" else res.text, task_data
                        )
                        results.append(result)
                        logger.debug(f"task {task_id}, proxy={str_proxy} done")
                        break # break the proxy loop
                    except Exception as error:
                        logger.error(
                            f"{type(error).__name__}, args={task_data}, text={res.text[:200]}, headers={headers}, cookies={cookies}, body={body}, params={params}"
                        )

                # handle exception on request
                except Exception as error:
                    # logger.error(f"{type(error).__name__}, task {task_id}, proxy={str_proxy}, error={error}")
                    logger.error(f"{type(error).__name__}, task {task_id}, proxy={str_proxy}")
                    add_to_bad_list(str_proxy)

        logger.debug(f"worker done, tasks={tasks_str}")
        return results

    return fetch


def parse_proxies(html: str) -> pd.DataFrame:
    """
    parse free-proxy-list.net page, keep only VN proxies
    :return: DataFrame with at least columns: IP Address, Port, Scheme
    """
    # the page has several tables; the proxy list is the one with 'IP:Port' and 'Protocol' columns
    tables = pd.read_html(StringIO(html))
    df = next((t for t in tables if {"IP:Port", "Protocol", "Country"} <= set(t.columns)), None)
    if df is None:
        raise ValueError(f"proxy table not found, layout changed? columns={[list(t.columns) for t in tables]}")
    df = df[df["Country"] == "Vietnam"].copy()
    df[["IP Address", "Port"]] = df["IP:Port"].str.split(":", n=1, expand=True).reindex(columns=[0, 1])
    # 'HTTPS' means the proxy can tunnel https, we still talk plain http to the proxy itself
    # socks schemes need PySocks
    df["Scheme"] = df["Protocol"].map({"HTTP": "http", "HTTPS": "http", "SOCKS4": "socks4", "SOCKS5": "socks5"})
    return df.dropna(subset=["Scheme"])


def get_proxies(force_refresh: bool = False):
    # cache across workers so the proxy list is scraped once, not per fetch batch
    global _proxies_cache
    if _proxies_cache is not None and not force_refresh:
        return _proxies_cache
    with _proxies_lock:
        if _proxies_cache is not None and not force_refresh:
            return _proxies_cache
        try:
            resp = requests.get('https://free-proxy-list.net/', timeout=TIMEOUT)
            resp.raise_for_status()
            df = parse_proxies(resp.text)
            logger.info(f"found {len(df)} VN proxies")
        except Exception as e:
            logger.error(f"Failed to fetch proxy list: {type(e).__name__}: {e}")
            return pd.DataFrame()  # return an empty DataFrame or handle it as needed
        _proxies_cache = df
        return df


def add_to_bad_list(item):
    with lock:
        bad_proxies.add(item)
