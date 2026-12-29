import importlib
import sys
import unittest
from unittest import mock

import isolamento  # noqa: F401
from clima import localizacao as l

# respostas reais do Nominatim (/reverse, jsonv2, zoom=10), recortadas
SAO_PAULO = {"name": "São Paulo", "addresstype": "municipality", "address": {
    "municipality": "São Paulo", "state": "São Paulo", "ISO3166-2-lvl4": "BR-SP",
    "region": "Região Sudeste", "country": "Brasil", "country_code": "br"}}
CODAJAS = {"name": "Codajás", "addresstype": "town", "address": {
    "town": "Codajás", "state": "Amazonas", "ISO3166-2-lvl4": "BR-AM",
    "region": "Região Norte", "country": "Brasil", "country_code": "br"}}
LISBOA = {"name": "Arroios", "addresstype": "village", "address": {
    "village": "Arroios", "city": "Lisboa", "county": "Lisboa", "ISO3166-2-lvl6": "PT-11",
    "country": "Portugal", "country_code": "pt"}}
PLANO_PILOTO = {"name": "Plano Piloto", "addresstype": "city", "address": {
    "city": "Plano Piloto", "state": "Distrito Federal", "ISO3166-2-lvl4": "BR-DF",
    "region": "Região Centro-Oeste", "country": "Brasil", "country_code": "br"}}
OCEANO = {"error": "Unable to geocode"}


class TestReverso(unittest.TestCase):
    def test_municipio_sem_city(self):
        self.assertEqual(l.interpretar_reverso(SAO_PAULO, -23.5512, -46.6349), {
            "nome": "São Paulo", "regiao": "São Paulo, Brasil", "pais": "BR",
            "lat": -23.55, "lon": -46.63})

    def test_town(self):
        c = l.interpretar_reverso(CODAJAS, -3.45, -62.9)
        self.assertEqual((c["nome"], c["regiao"]), ("Codajás", "Amazonas, Brasil"))

    def test_cidade_vale_mais_que_freguesia_e_sem_estado(self):
        c = l.interpretar_reverso(LISBOA, 38.72, -9.14)
        self.assertEqual((c["nome"], c["regiao"], c["pais"]), ("Lisboa", "Portugal", "PT"))

    def test_distrito_federal_vira_brasilia(self):
        self.assertEqual(l.interpretar_reverso(PLANO_PILOTO, -15.79, -47.88)["nome"], "Brasília")

    def test_sem_cidade(self):
        self.assertIsNone(l.interpretar_reverso(OCEANO, -10, -30))


class TestCasarComBusca(unittest.TestCase):
    def setUp(self):
        self.cidade = l.interpretar_reverso(SAO_PAULO, -23.6, -46.7)

    def r(self, nome, lat, lon, pais="BR"):
        return {"nome": nome, "regiao": "x", "pais": pais, "lat": lat, "lon": lon}

    def test_escolhe_a_homonima_mais_proxima(self):
        certa = self.r("Sao Paulo", -23.5475, -46.6361)
        longe = self.r("São Paulo", -3.38, -68.87)
        self.assertIs(l.casar_com_busca(self.cidade, [longe, certa]), certa)

    def test_sem_equivalente_fica_a_do_reverso(self):
        outros = [self.r("São Paulo", -3.38, -68.87), self.r("Osasco", -23.53, -46.79),
                  self.r("São Paulo", -23.55, -46.63, "PY")]
        self.assertIs(l.casar_com_busca(self.cidade, outros), self.cidade)


class TestCidadeEm(unittest.TestCase):
    def test_envia_coordenadas_arredondadas(self):
        with mock.patch.object(l.api, "obter_json", return_value=SAO_PAULO) as rede, \
                mock.patch.object(l.api, "buscar_cidades", side_effect=OSError):
            c = l.cidade_em(-23.551234, -46.634321)
        self.assertEqual((rede.call_args[0][1]["lat"], rede.call_args[0][1]["lon"]), (-23.55, -46.63))
        self.assertEqual(c["nome"], "São Paulo")  # a busca caiu, o reverso basta

    def test_erros_com_mensagem(self):
        with mock.patch.object(l.api, "obter_json", side_effect=OSError("sem rede")):
            with self.assertRaisesRegex(l.ErroLocalizacao, "conexão"):
                l.cidade_em(0, 0)
        with mock.patch.object(l.api, "obter_json", return_value=OCEANO):
            with self.assertRaisesRegex(l.ErroLocalizacao, "Nenhuma cidade"):
                l.cidade_em(-10, -30)


class TestErrosGeoclue(unittest.TestCase):
    def test_mensagens(self):
        negado = "GDBus.Error:org.freedesktop.DBus.Error.AccessDenied: "
        casos = {
            negado + "Geolocation disabled for UID 1000": l.MSG_DESLIGADO,
            "GDBus.Error:org.freedesktop.portal.Error.NotAllowed: Location services disabled":
                l.MSG_DESLIGADO,
            negado + "Agent rejected 'x' for user '1000'.": l.MSG_NEGADA,
            negado + "'x' disallowed, no agent for UID 1000": l.MSG_INDISPONIVEL,
            "GDBus.Error:org.freedesktop.DBus.Error.ServiceUnknown: The name is not activatable":
                l.MSG_INDISPONIVEL,
            "Start failed": l.MSG_PORTAL,
            "outra coisa": l.MSG_FALHA,
        }
        for texto, esperado in casos.items():
            self.assertEqual(l.mensagem_de_erro(texto), esperado, texto)


class TestSemGeoclue(unittest.TestCase):
    def tearDown(self):
        importlib.reload(l)

    def test_importa_e_avisa(self):
        import gi

        original = gi.require_version

        def sem_geoclue(nome, versao):
            if nome == "Geoclue":
                raise ValueError("Namespace Geoclue not available")
            original(nome, versao)

        with mock.patch.object(gi, "require_version", sem_geoclue):
            importlib.reload(l)
        self.assertFalse(l.disponivel())
        erros = []
        l.obter_coordenadas(self.fail, erros.append, None)
        self.assertEqual(str(erros[0]), l.MSG_INDISPONIVEL)

    def test_importerror(self):
        with mock.patch.dict(sys.modules, {"gi.repository.Geoclue": None}):
            import gi.repository
            guardado = gi.repository.__dict__.pop("Geoclue", None)
            try:
                importlib.reload(l)
                self.assertFalse(l.disponivel())
            finally:
                if guardado is not None:
                    gi.repository.Geoclue = guardado


if __name__ == "__main__":
    unittest.main()
