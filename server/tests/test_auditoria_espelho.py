import unittest
import hashlib
import io
import json
import ssl
import tempfile
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from database import Base
from models import Funcionario, FuncionarioLoja, Loja
from services.auditoria import (
    converter_para_horario_local,
    descrever_acao_auditoria,
    formatar_detalhes_auditoria,
)
from services.atualizacoes import (
    baixar_instalador,
    obter_ultima_release,
    ler_modo_atualizacao,
    salvar_modo_atualizacao,
)
from services.espelho import EspelhoAFD
from services.idclass import IDClass
from routes.afd import _omitir_loja_sem_resultados
from routes.funcionarios import (
    _normalizar_cpf_relogio,
    router as funcionarios_router,
)


class EditarFuncionarioEmpresaTests(unittest.IsolatedAsyncioTestCase):
    async def test_edicao_atualiza_somente_o_perfil_da_empresa_selecionada(self):
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(engine)
        test_session = sessionmaker(bind=engine)
        db = test_session()
        loja_a = Loja(numero=1, nome="Empresa A", ip="127.0.0.1")
        loja_b = Loja(numero=2, nome="Empresa B", ip="127.0.0.2")
        funcionario = Funcionario(
            matricula="100",
            nome="Nome compartilhado antigo",
            cpf="01234567890",
            pis="12345678901",
            ativo=True,
            administrador=False,
        )
        db.add_all([loja_a, loja_b, funcionario])
        db.flush()
        db.add_all([
            FuncionarioLoja(
                funcionario_id=funcionario.id,
                loja_id=loja_a.id,
                nome="Perfil A",
                matricula="101",
                ativo=True,
                administrador=False,
                codigo=11,
                rfid=12,
                bars="13",
                perfil_inicializado=True,
            ),
            FuncionarioLoja(
                funcionario_id=funcionario.id,
                loja_id=loja_b.id,
                nome="Perfil B",
                matricula="201",
                ativo=True,
                administrador=False,
                codigo=21,
                rfid=22,
                bars="23",
                perfil_inicializado=True,
            ),
        ])
        db.commit()
        funcionario_id = funcionario.id
        loja_a_id = loja_a.id
        loja_b_id = loja_b.id
        db.close()

        with patch(
            "routes.funcionarios.SessionLocal",
            test_session,
        ), patch(
            "routes.funcionarios.sincronizar_funcionario_relogio",
            return_value={"success": True, "loja": 1, "nome": "Empresa A"},
        ) as sincronizar:
            endpoint = next(
                route.endpoint
                for route in funcionarios_router.routes
                if route.path == "/funcionarios/{funcionario_id}/editar"
                and "POST" in route.methods
            )
            await endpoint(
                funcionario_id=funcionario_id,
                loja_edicao=loja_a_id,
                matricula="102",
                nome="Perfil A atualizado",
                pis="12345678901",
                cpf="01234567890",
                codigo="11",
                rfid="12",
                bars="13",
                ativo="true",
                administrador="false",
                enviar_biometrias="true",
                lojas=[loja_a_id, loja_b_id],
            )

        db = test_session()
        funcionario = db.get(Funcionario, funcionario_id)
        perfil_a = db.query(FuncionarioLoja).filter_by(
            funcionario_id=funcionario_id,
            loja_id=loja_a_id,
        ).one()
        perfil_b = db.query(FuncionarioLoja).filter_by(
            funcionario_id=funcionario_id,
            loja_id=loja_b_id,
        ).one()

        self.assertEqual(perfil_a.nome, "Perfil A atualizado")
        self.assertEqual(perfil_a.matricula, "102")
        self.assertEqual(perfil_b.nome, "Perfil B")
        self.assertEqual(perfil_b.matricula, "201")
        self.assertEqual(funcionario.nome, "Nome compartilhado antigo")
        self.assertEqual(funcionario.matricula, "100")
        self.assertEqual(funcionario.cpf, "01234567890")
        self.assertEqual(funcionario.pis, "12345678901")
        sincronizar.assert_called_once()
        perfil_sincronizado = sincronizar.call_args.args[0]
        self.assertEqual(perfil_sincronizado.nome, "Perfil A atualizado")
        self.assertEqual(perfil_sincronizado.matricula, "102")
        db.close()
        engine.dispose()


class AuditoriaHorarioTests(unittest.TestCase):
    def test_converte_horario_utc_sem_fuso_para_horario_local(self):
        convertido = converter_para_horario_local(
            datetime(2026, 11, 4, 10, 15, 0)
        )

        self.assertEqual(
            convertido.isoformat(),
            "2026-11-04T07:15:00-03:00",
        )

    def test_descreve_consulta_de_espelho_em_linguagem_clara(self):
        self.assertEqual(
            descrever_acao_auditoria("consultou_espelho", "espelho_ponto"),
            "Consultou o espelho de ponto",
        )

    def test_formata_detalhes_sem_exibir_metodo_http(self):
        detalhes = formatar_detalhes_auditoria(
            json.dumps(
                {
                    "metodo": "POST",
                    "data_inicial": "2026-11-01",
                    "total_marcacoes": 12,
                }
            )
        )

        self.assertEqual(
            detalhes,
            [
                ("Data inicial", "2026-11-01"),
                ("Marcações encontradas", "12"),
            ],
        )


class EspelhoFuncionariosComMarcacoesTests(unittest.TestCase):
    def test_omite_marcacao_repetida_com_crc_diferente_sem_omitir_nsr_distinto(self):
        data_hora = "2026-11-30T07:18:00-0300"
        identificador = "006445230695"
        primeira = f"0002987563{data_hora}{identificador}"
        repetida = f"{primeira}ABCD"
        outra_marcacao = f"0002988203{data_hora}{identificador}EFGH"

        resultado = EspelhoAFD(layout=671).processar(
            "\r\n".join([primeira, repetida, outra_marcacao]),
            layout=671,
            data_inicial="2026-11-30",
            data_final="2026-11-30",
        )

        funcionario = resultado["funcionarios"][0]
        self.assertEqual(len(funcionario["marcacoes"]), 2)
        self.assertEqual(
            [marcacao["nsr"] for marcacao in funcionario["marcacoes"]],
            ["000298756", "000298820"],
        )

    def test_remove_zero_de_preenchimento_do_cpf_671_preservando_zero_real(self):
        data_hora = "2026-11-03T08:00:00-0300"
        cpf = "01234567890"
        identificador_afd = "0" + cpf
        registros = [
            f"0000000015{data_hora}0{identificador_afd}Daniel Luiz Ribeiro",
            f"0000000033{data_hora}{identificador_afd}",
        ]

        resultado = EspelhoAFD(layout=671).processar(
            "\r\n".join(registros),
            layout=671,
            data_inicial="2026-11-03",
            data_final="2026-11-03",
        )

        funcionario = resultado["funcionarios"][0]
        self.assertEqual(funcionario["cpf"], cpf)
        self.assertEqual(funcionario["identificador"], cpf)
        self.assertEqual(len(funcionario["marcacoes"]), 1)

    def test_omite_funcionario_sem_marcacoes_no_periodo(self):
        data_hora = "2026-11-03T08:00:00-0300"
        funcionario_com_marcacao = "000000000001"
        funcionario_sem_marcacao = "000000000002"
        registros = [
            f"0000000015{data_hora}0{funcionario_com_marcacao}Funcionario com ponto",
            f"0000000025{data_hora}0{funcionario_sem_marcacao}Funcionario sem ponto",
            f"0000000033{data_hora}{funcionario_com_marcacao}",
        ]

        resultado = EspelhoAFD(layout=671).processar(
            "\r\n".join(registros),
            layout=671,
            data_inicial="2026-11-03",
            data_final="2026-11-03",
        )

        self.assertEqual(
            [funcionario["identificador"] for funcionario in resultado["funcionarios"]],
            [funcionario_com_marcacao[1:]],
        )

    def test_omite_loja_sem_resultados_ao_consultar_todas(self):
        self.assertTrue(
            _omitir_loja_sem_resultados(
                funcionarios=[],
                todas_lojas=True,
                busca="",
            )
        )

    def test_omite_loja_sem_funcionario_encontrado_na_busca(self):
        self.assertTrue(
            _omitir_loja_sem_resultados(
                funcionarios=[],
                todas_lojas=False,
                busca="Tetsuo",
            )
        )

    def test_preserva_loja_selecionada_sem_busca(self):
        self.assertFalse(
            _omitir_loja_sem_resultados(
                funcionarios=[],
                todas_lojas=False,
                busca="",
            )
        )

    def test_preserva_loja_com_funcionarios_com_marcacoes(self):
        self.assertFalse(
            _omitir_loja_sem_resultados(
                funcionarios=[{"nome": "Funcionário", "marcacoes": [{}]}],
                todas_lojas=True,
                busca="Tetsuo",
            )
        )


class AtualizacaoTests(unittest.TestCase):
    def test_normaliza_cpf_numerico_do_relogio_com_zero_a_esquerda(self):
        self.assertEqual(
            _normalizar_cpf_relogio(1234567890),
            "01234567890",
        )
        self.assertEqual(
            _normalizar_cpf_relogio("01234567890"),
            "01234567890",
        )

    def test_encontra_usuario_com_matricula_com_zero_a_esquerda(self):
        equipamento = IDClass("127.0.0.1")
        usuario = {"registration": 123}

        with patch.object(
            equipamento,
            "load_all_users",
            return_value=[usuario],
        ):
            encontrado = equipamento.get_user_by_registration("00123")

        self.assertIs(encontrado, usuario)

    def test_sincronizar_usuario_nao_reenvia_templates_a_usuario_existente(self):
        equipamento = IDClass("127.0.0.1")

        with patch.object(
            equipamento,
            "get_user_by_registration",
            return_value={"registration": 123},
        ), patch.object(
            equipamento,
            "update_users",
            return_value={"success": True},
        ) as atualizar:
            equipamento.sincronizar_usuario(
                nome="Daniel Luiz Ribeiro",
                matricula="123",
                cpf="12345678901",
                templates=[{"finger_id": 0}],
                mode=671,
            )

        usuario = atualizar.call_args.kwargs["users"][0]
        self.assertNotIn("templates", usuario)

    def test_detecta_release_e_asset_windows(self):
        release = {
            "tag_name": "chronosnap-v1.0.18",
            "name": "ChronoSnap 1.0.18",
            "body": "Correções e melhorias",
            "html_url": "https://github.com/tr6499/ChronoSnap/releases/tag/1.0.18",
            "published_at": "2026-11-05T12:00:00Z",
            "assets": [
                {
                    "name": "ChronoSnap-Setup-1.0.18.exe",
                    "browser_download_url": (
                        "https://github.com/tr6499/ChronoSnap/releases/download/"
                        "1.0.18/ChronoSnap-Setup-1.0.18.exe"
                    ),
                    "digest": "sha256:" + ("a" * 64),
                    "size": 20,
                }
            ],
        }
        with patch(
            "services.atualizacoes.urlopen",
            return_value=io.BytesIO(json.dumps(release).encode("utf-8")),
        ) as abrir_url:
            resultado = obter_ultima_release()

        contexto = abrir_url.call_args.kwargs["context"]
        self.assertIsInstance(contexto, ssl.SSLContext)
        self.assertEqual(contexto.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(contexto.check_hostname)
        self.assertTrue(resultado["atualizacao_disponivel"])
        self.assertEqual(resultado["versao_disponivel"], "1.0.18")
        self.assertIsNotNone(resultado["instalador"])

    def test_baixa_instalador_e_valida_sha256(self):
        conteudo = b"ChronoSnap installer"
        release = {
            "instalador": {
                "url": (
                    "https://github.com/tr6499/ChronoSnap/releases/download/"
                    "1.0.18/ChronoSnap-Setup-1.0.18.exe"
                ),
                "sha256": hashlib.sha256(conteudo).hexdigest(),
            }
        }

        class FakeResponse(io.BytesIO):
            headers = {"Content-Length": str(len(conteudo))}

        with tempfile.TemporaryDirectory() as diretorio:
            destino = Path(diretorio) / "installer.exe"
            with patch(
                "services.atualizacoes.urlopen",
                return_value=FakeResponse(conteudo),
            ):
                resultado = baixar_instalador(release, destino)

            self.assertEqual(resultado.read_bytes(), conteudo)

    def test_modo_de_atualizacao_persiste_em_arquivo_separado(self):
        with tempfile.TemporaryDirectory() as diretorio:
            caminho_original = Path(diretorio) / "atualizacoes.json"
            with patch(
                "services.atualizacoes.ARQUIVO_CONFIG_ATUALIZACAO",
                caminho_original,
            ):
                self.assertEqual(ler_modo_atualizacao(), "manual")
                salvar_modo_atualizacao("automatico")
                self.assertEqual(ler_modo_atualizacao(), "automatico")
