"""Use the scraper straight from Python, no server needed.

    python main.py

Each call validates its params with the same schema the API uses (so the
defaults apply) and returns the same JSON the API does, except that a list
keeps its `pagination` block instead of next / previous links. The results
are written to output/*.json.
"""
import json
import os

from yandex import api, schemas
from schema_fields import load_query

os.makedirs("output", exist_ok=True)


def run(schema_cls, impl, **params):
    data, error = load_query(schema_cls, {k: str(v) for k, v in params.items()})
    if error:
        raise ValueError(error)
    return impl(**data)


def save(name, data):
    path = os.path.join("output", name)
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"saved {path}")


if __name__ == "__main__":
    # Golden Gate Bridge on Yandex: 10 web results with snippet, date and sitelinks, plus the
    # knowledge panel, images, videos and places Yandex shows beside them
    save("search.json", run(schemas.SearchSchema, api.search, query='Golden Gate Bridge'))

    # what Yandex's search box suggests as you type
    save("search_suggestions.json", run(schemas.SearchSuggestionsSchema, api.search_suggestions, query='raspberry pi'))

    # 30 images a page: full-size link, width, height, file type and size, source page and other sizes
    save("images_search.json", run(schemas.ImagesSearchSchema, api.images_search, query='golden retriever puppy'))
