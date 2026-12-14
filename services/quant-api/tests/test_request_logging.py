import logging

from app.infra.request_logging import RequestPathFilter, configure_request_logging


def test_connection_paths_do_not_include_query_params():
    configure_request_logging()
    configure_request_logging()
    logger = logging.getLogger("uvicorn.error")
    assert len([f for f in logger.filters if isinstance(f, RequestPathFilter)]) == 1
    record = logger.makeRecord(logger.name, logging.INFO, "app", 10, '%s "%s %s" [accepted]',
                               ("client", "WebSocket", "/ws/test?filter=private&day=1"), None)
    assert logger.filter(record)
    assert record.getMessage() == 'client "WebSocket /ws/test" [accepted]'
    plain = logger.makeRecord(logger.name, logging.INFO, "app", 10,
                              'connection "/ws/test?value=private" closed', (), None)
    assert logger.filter(plain)
    assert plain.getMessage() == 'connection "/ws/test" closed'


def test_http_preserves_formatter_shape():
    configure_request_logging()
    logger = logging.getLogger("uvicorn.access")
    record = logger.makeRecord(logger.name, logging.INFO, "app", 10, '%s - "%s %s HTTP/%s" %d',
                               ("client", "GET", "/market/search?q=private", "1.1", 200), None)
    assert logger.filter(record)
    assert record.args == ("client", "GET", "/market/search", "1.1", 200)
