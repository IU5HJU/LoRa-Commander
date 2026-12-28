"""Le prove non escono mai su Internet: solo i server finti su questo computer."""
import urllib.request

_open = urllib.request.urlopen


def _local_only(request, *args, **kwargs):
    url = request if isinstance(request, str) else request.full_url
    if not url.startswith("http://127.0.0.1:"):
        raise OSError("nelle prove non si scarica niente: " + url)
    return _open(request, *args, **kwargs)


urllib.request.urlopen = _local_only
