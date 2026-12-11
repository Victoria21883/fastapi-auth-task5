from collections import Counter
from time import perf_counter

from fastapi.responses import PlainTextResponse


def install_metrics(app):
    requests = Counter()
    total_time = 0.0
    active_requests = 0

    @app.middleware('http')
    async def count_requests(request, call_next):
        nonlocal active_requests, total_time
        if request.url.path == '/metrics':
            return await call_next(request)

        started = perf_counter()
        active_requests += 1
        status_group = '5xx'
        try:
            response = await call_next(request)
            status_group = f'{response.status_code // 100}xx'
            return response
        finally:
            requests[status_group] += 1
            total_time += perf_counter() - started
            active_requests -= 1

    @app.get('/metrics', include_in_schema=False)
    async def metrics():
        lines = [
            '# TYPE auth_http_requests_total counter',
            *(f'auth_http_requests_total{{status_group="{group}"}} {requests[group]}'
              for group in ('2xx', '3xx', '4xx', '5xx')),
            '# TYPE auth_http_request_duration_seconds_total counter',
            f'auth_http_request_duration_seconds_total {total_time:.6f}',
            '# TYPE auth_http_requests_in_progress gauge',
            f'auth_http_requests_in_progress {active_requests}',
        ]
        return PlainTextResponse('\n'.join(lines) + '\n',
                                 media_type='text/plain; version=0.0.4')
