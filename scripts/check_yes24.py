import asyncio
import json
import os

import httpx
from dotenv import load_dotenv
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env", override=True)

API_KEY = os.getenv("YES24_API_KEY")
BASE_URL = os.getenv(
    "YES24_BASE_URL",
    "https://apis.yes24.com/v1",
).rstrip("/")


async def request(client, path, params=None):
    response = await client.get(path, params=params)

    print(f"\nHTTP Status: {response.status_code}")

    response.raise_for_status()

    result = response.json()

    if not result.get("success"):
        raise RuntimeError(
            f"{result.get('errorCode')}: "
            f"{result.get('message')}"
        )

    return result.get("data") or {}


async def main():
    if not API_KEY:
        raise RuntimeError("YES24_API_KEY가 설정되지 않았습니다.")

    headers = {
        "X-Api-Key": API_KEY
    }

    async with httpx.AsyncClient(
        base_url=BASE_URL,
        headers=headers,
        timeout=30.0,
    ) as client:

        print("\n===== 도서 검색 =====")

        search_data = await request(
            client,
            "goods/itemList",
            params={
                "query": "삼체",
                "category": "BOOK",
                "page": 1,
                "pageSize": 5,
                "detail": "N",
            },
        )

        items = search_data.get("items", [])

        print("전체 검색 결과:", search_data.get("totalCount"))

        for item in items:
            print({
                "itemId": item.get("itemId"),
                "title": item.get("title"),
                "author": item.get("author"),
                "isbn13": item.get("isbn13"),
            })

        if items:
            item_id = items[0]["itemId"]

            print("\n===== 도서 상세 조회 =====")

            detail_data = await request(
                client,
                "goods/itemDetail",
                params={
                    "searchType": "ItemId",
                    "query": item_id,
                    "detail": "Y",
                },
            )

            print(json.dumps(
                detail_data,
                ensure_ascii=False,
                indent=2,
            ))

        print("\n===== 카테고리 조회 =====")

        category_data = await request(
            client,
            "category/list",
        )

        print(json.dumps(
            category_data,
            ensure_ascii=False,
            indent=2,
        )[:3000])


if __name__ == "__main__":
    asyncio.run(main())