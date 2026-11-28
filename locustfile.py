import re
from locust import HttpUser, task, between


class UsuarioTallerKotoduo(HttpUser):
    """Simula usuarios concurrentes consultando el estado de órdenes (CP-06 / REQ-NF-03)."""
    wait_time = between(1, 2)

    def on_start(self):
        resp = self.client.get('/')
        match = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', resp.text)
        if match:
            self.client.post(
                '/',
                {
                    'username': 'vendedor_koto',
                    'password': 'Kotoduo2026!',
                    'csrfmiddlewaretoken': match.group(1),
                },
            )

    @task(3)
    def consultar_tablero_vendedor(self):
        self.client.get('/vendedor/')

    @task(1)
    def buscar_orden_especifica(self):
        self.client.get('/vendedor/?q=KOT-1201')