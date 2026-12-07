"""socket.create_connection with every resolved address at once (Happy Eyeballs), for the HTTP connections of the
tools that talk to GameBanana.

Why: CPython tries a host's addresses one after another with the full timeout each, which stalls for tens of seconds
when IPv6 is blackholed but IPv4 answers (or the reverse). Importing this module makes every http.client connection
race them (`race_create_connection`); gamebanana.py imports it.

Usage: import happy_eyeballs  (from a script of tools/mod, with its folder on sys.path)
"""

import http.client
import queue
import socket
import threading
import time


def race_create_connection(address, timeout=socket._GLOBAL_DEFAULT_TIMEOUT, source_address=None):
    """socket.create_connection with every resolved address at once, staggered (Happy Eyeballs): CPython tries them
    one after another with the full timeout each, which stalls for tens of seconds when IPv6 is blackholed but IPv4
    answers (or the reverse). The first connection wins and the losers are closed; when all fail, the error comes
    as soon as the last one has."""
    host, port = address
    addrs = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    if len(addrs) < 2:
        return socket.create_connection(address, timeout, source_address)
    results: queue.Queue = queue.Queue()
    lock = threading.Lock()
    won = []

    def attempt(family, kind, proto, addr):
        sock = None
        try:
            sock = socket.socket(family, kind, proto)
            if timeout is not socket._GLOBAL_DEFAULT_TIMEOUT:
                sock.settimeout(timeout)
            if source_address:
                sock.bind(source_address)
            sock.connect(addr)
        except OSError as e:
            if sock:
                sock.close()
            results.put(e)
            return
        with lock:
            first = not won
            if first:
                won.append(sock)
                results.put(sock)
        if not first:
            sock.close()

    deadline = None if timeout in (None, socket._GLOBAL_DEFAULT_TIMEOUT) else time.monotonic() + timeout
    started = failed = 0
    last: OSError | None = None
    while failed < len(addrs):
        remaining = None if deadline is None else deadline - time.monotonic()
        if remaining is not None and remaining <= 0:
            with lock:
                if won:
                    won[0].close()
                else:
                    won.append(None)  # a connection finishing later must close itself
            raise TimeoutError(f"connecting to {host}:{port} timed out") from last
        if started < len(addrs):
            family, kind, proto, _, addr = addrs[started]
            threading.Thread(target=attempt, args=(family, kind, proto, addr), daemon=True).start()
            started += 1
        wait = 0.25 if started < len(addrs) else None
        if remaining is not None:
            wait = min(wait, remaining) if wait is not None else remaining
        try:
            got = results.get(timeout=wait)
        except queue.Empty:
            continue
        if isinstance(got, OSError):
            failed, last = failed + 1, got
            continue
        return got
    raise last or OSError(f"no address of {host}:{port} answered")


_orig_init = http.client.HTTPConnection.__init__


def _init(self, *args, **kwargs):
    _orig_init(self, *args, **kwargs)
    self._create_connection = race_create_connection   # connect() keeps its TCP_NODELAY and its proxy tunnel


http.client.HTTPConnection.__init__ = _init
