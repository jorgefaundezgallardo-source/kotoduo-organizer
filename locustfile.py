import os
import re
from dotenv import load_dotenv
from locust import HttpUser, task, between

load_dotenv()


class UsuarioTallerKotoduo(HttpUser):
    """Simula usuarios concurrentes autenticados consultando órdenes en SQLite (CP-06 / REQ-NF-03)."""
    wait_time = between(1, 2)

    def on_start(self):
        username = os.getenv('LOCUST_USER', '').strip()
        password = os.getenv('LOCUST_PASS', '').strip()
        if not username or not password:
            raise RuntimeError('Define LOCUST_USER y LOCUST_PASS antes de ejecutar Locust.')

        base_url = self.host.rstrip('/')
        resp = self.client.get('/')
        match = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', resp.text)
        if not match:
            raise RuntimeError('No se encontró el token CSRF en la página de inicio.')

        self.client.post(
            '/',
            data={
                'username': username,
                'password': password,
                'csrfmiddlewaretoken': match.group(1),
            },
            headers={
                'Referer': f'{base_url}/',
                'Origin': base_url,
            },
        )

    @task(3)
    def consultar_tablero_vendedor(self):
        esperado = f'{self.host.rstrip("/")}/vendedor/'
        with self.client.get('/vendedor/', catch_response=True) as resp:
            if resp.status_code != 200 or not resp.url.startswith(esperado):
                resp.failure(f'Sesión no válida o redirección inesperada: {resp.url}')

    @task(1)
    def buscar_orden_especifica(self):
        esperado = f'{self.host.rstrip("/")}/vendedor/'
        with self.client.get('/vendedor/?q=KOT-1201', catch_response=True) as resp:
            if resp.status_code != 200 or not resp.url.startswith(esperado):
                resp.failure(f'Búsqueda sin sesión activa: {resp.url}')