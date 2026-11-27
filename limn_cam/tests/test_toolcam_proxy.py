# The tool camera's API passed through to the plot server it is plugged into (limn_cam/toolcam_web.py proxy)
import httpx
from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient

from limn_cam.toolcam_web import proxy


def upstream():
    '''Stands in for the Pi's plot server.'''
    app = FastAPI()

    @app.get('/api/toolcam')
    def state():
        return {'connected': True}

    @app.post('/api/toolcam/leds')
    def leds(body: dict = Body(...)):
        return {'got': body}

    @app.get('/api/toolcam/picture.jpg')
    def picture(view: str = ''):
        if view == 'nope':
            raise HTTPException(400, 'view: one of ...')
        return StreamingResponse(iter([b'jpeg:' + view.encode()]), media_type='image/jpeg',
                                 headers={'Cache-Control': 'no-store'})

    @app.get('/api/toolcam/stream.mjpg')
    def stream():
        parts = (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n%d\r\n' % i for i in range(3))
        return StreamingResponse(parts, media_type='multipart/x-mixed-replace; boundary=frame')

    return app


def client(transport):
    app = FastAPI()
    app.include_router(proxy('http://pi:4219/', transport))
    return TestClient(app)


def test_passed_through():
    c = client(httpx.ASGITransport(upstream()))
    assert c.get('/api/toolcam').json() == {'connected': True}
    assert c.post('/api/toolcam/leds', json={'led': 'W', 'on': True}).json() == {'got': {'led': 'W', 'on': True}}
    r = c.get('/api/toolcam/picture.jpg', params={'view': 'grey'})
    assert (r.content, r.headers['content-type'], r.headers['cache-control']) == (b'jpeg:grey', 'image/jpeg', 'no-store')
    r = c.get('/api/toolcam/picture.jpg', params={'view': 'nope'})
    assert (r.status_code, r.json()) == (400, {'detail': 'view: one of ...'})
    r = c.get('/api/toolcam/stream.mjpg')
    assert r.headers['content-type'].startswith('multipart/x-mixed-replace')
    assert r.content.count(b'--frame') == 3


def test_pi_down():
    def refuse(request):
        raise httpx.ConnectError('refused', request=request)
    r = client(httpx.MockTransport(refuse)).get('/api/toolcam')
    assert r.status_code == 502 and 'http://pi:4219/' in r.json()['detail']
