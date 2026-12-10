"""Install the merge subprocess's offline transport before litsearch is imported."""
import io
import os
import sys
import urllib.parse
import urllib.request


def reject(reason):
    # litsearch catches network exceptions during enrichment. Make violations visible.
    print(reason, file=sys.stderr, flush=True)
    os._exit(86)


def block_socket(event, args):
    if event.startswith("socket."):
        reject("Unexpected network access: " + event)


def offline_urlopen(request, **kwargs):
    url = urllib.parse.urlsplit(request.full_url)
    if (request.get_method(), url.scheme, url.netloc, url.path) == (
        "GET", "https", "api.openalex.org", "/sources"
    ):
        return io.BytesIO(b'{"results": []}')
    reject("Unexpected request in merge")


sys.addaudithook(block_socket)
urllib.request.urlopen = offline_urlopen
print("litsearch offline guard active", file=sys.stderr)
