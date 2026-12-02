import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import Funcionario, FuncionarioLoja, Loja
from routes.funcionarios import (
    router as funcionarios_router,
    sincronizar_biometrias_funcionario_relogio,
)
from services.users_sync import sincronizar_usuarios


class BiometriaSyncTests(unittest.IsolatedAsyncioTestCase):
    def _criar_banco(self):
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(engine)
        return engine, sessionmaker(bind=engine)

    def test_importa_biometrias_do_relogio_para_funcionario_existente(self):
        engine, test_session = self._criar_banco()
        db = test_session()
        loja = Loja(
            numero=1,
            nome="Loja origem",
            ip="127.0.0.1",
            afd_layout="legado",
        )
        funcionario = Funcionario(
            matricula="123",
            nome="Funcionario",
            pis="12345678901",
            ativo=True,
            administrador=False,
            biometrias=None,
        )
        db.add_all([loja, funcionario])
        db.flush()
        db.add(FuncionarioLoja(
            funcionario_id=funcionario.id,
            loja_id=loja.id,
            matricula="123",
            nome="Funcionario",
            ativo=True,
            administrador=False,
            perfil_inicializado=True,
        ))
        loja_id = loja.id
        funcionario_id = funcionario.id
        db.commit()
        db.close()

        biometrias = [{"finger_id": 0, "template": "opaque"}]
        with patch("services.users_sync.SessionLocal", test_session), patch(
            "services.users_sync.IDClass"
        ) as idclass:
            equipamento = idclass.return_value
            equipamento.load_all_users.return_value = [{
                "registration": "123",
                "name": "Funcionario",
                "pis": "12345678901",
                "templates": biometrias,
                "templates_count": 1,
            }]
            resultado = sincronizar_usuarios(loja_id)

        db = test_session()
        funcionario = db.get(Funcionario, funcionario_id)
        relacionamento = db.query(FuncionarioLoja).filter_by(
            funcionario_id=funcionario_id,
            loja_id=loja_id,
        ).one()
        self.assertEqual(resultado["funcionarios_atualizados"], 1)
        self.assertEqual(json.loads(funcionario.biometrias), biometrias)
        self.assertEqual(json.loads(relacionamento.biometrias), biometrias)
        db.close()
        engine.dispose()

    async def test_edicao_envia_apenas_templates_para_vinculos_existentes(self):
        engine, test_session = self._criar_banco()
        db = test_session()
        loja_origem = Loja(
            numero=1,
            nome="Loja origem",
            ip="127.0.0.1",
            afd_layout="legado",
        )
        loja_destino = Loja(
            numero=2,
            nome="Loja destino",
            ip="127.0.0.2",
            afd_layout="legado",
        )
        funcionario = Funcionario(
            matricula="100",
            nome="Nome central",
            cpf="01234567890",
            pis="12345678901",
            ativo=True,
            administrador=False,
        )
        db.add_all([loja_origem, loja_destino, funcionario])
        db.flush()
        biometrias = [{"finger_id": 0, "template": "opaque"}]
        db.add_all([
            FuncionarioLoja(
                funcionario_id=funcionario.id,
                loja_id=loja_origem.id,
                nome="Perfil origem",
                matricula="101",
                ativo=True,
                administrador=False,
                codigo=11,
                rfid=12,
                bars="13",
                biometrias=json.dumps(biometrias),
                perfil_inicializado=True,
            ),
            FuncionarioLoja(
                funcionario_id=funcionario.id,
                loja_id=loja_destino.id,
                nome="Perfil destino",
                matricula="201",
                ativo=True,
                administrador=False,
                codigo=21,
                rfid=22,
                bars="23",
                perfil_inicializado=True,
            ),
        ])
        funcionario_id = funcionario.id
        loja_origem_id = loja_origem.id
        loja_destino_id = loja_destino.id
        db.commit()
        db.close()

        with patch(
            "routes.funcionarios.SessionLocal",
            test_session,
        ), patch(
            "routes.funcionarios._garantir_identificadores",
        ), patch(
            "routes.funcionarios.sincronizar_funcionario_relogio",
            return_value={"success": True, "loja": 1, "nome": "Loja origem"},
        ) as sincronizar_perfil, patch(
            "routes.funcionarios.sincronizar_biometrias_funcionario_relogio",
            return_value={
                "success": True,
                "biometrias_enviadas": True,
                "loja": 2,
                "nome": "Loja destino",
            },
        ) as sincronizar_biometrias:
            endpoint = next(
                route.endpoint
                for route in funcionarios_router.routes
                if route.path == "/funcionarios/{funcionario_id}/editar"
                and "POST" in route.methods
            )
            await endpoint(
                funcionario_id=funcionario_id,
                loja_edicao=loja_origem_id,
                matricula="101",
                nome="Perfil origem",
                pis="12345678901",
                cpf="01234567890",
                codigo="11",
                rfid="12",
                bars="13",
                ativo="true",
                administrador="false",
                enviar_biometrias="true",
                lojas=[loja_origem_id, loja_destino_id],
            )

        sincronizar_perfil.assert_not_called()
        sincronizar_biometrias.assert_called_once()
        perfil_destino = sincronizar_biometrias.call_args.args[0]
        self.assertEqual(perfil_destino.nome, "Perfil destino")
        self.assertEqual(perfil_destino.matricula, "201")
        self.assertEqual(
            sincronizar_biometrias.call_args.args[2],
            biometrias,
        )

        db = test_session()
        destino = db.query(FuncionarioLoja).filter_by(
            funcionario_id=funcionario_id,
            loja_id=loja_destino_id,
        ).one()
        self.assertEqual(destino.nome, "Perfil destino")
        self.assertEqual(destino.matricula, "201")
        self.assertEqual(json.loads(destino.biometrias), biometrias)
        db.close()
        engine.dispose()

    def test_atualiza_somente_templates_e_confirma_contagem(self):
        loja = SimpleNamespace(
            id=2,
            numero=2,
            nome="Loja destino",
            ip="127.0.0.2",
            usuario=None,
            senha=None,
            afd_layout="legado",
        )
        funcionario = SimpleNamespace(
            matricula="123",
            cpf="01234567890",
            pis="12345678901",
        )
        biometrias = [{"finger_id": 0, "template": "opaque"}]

        with patch("routes.funcionarios.IDClass") as idclass:
            equipamento = idclass.return_value
            equipamento.get_user_for_sync.side_effect = [
                {"registration": "123", "templates_count": 0},
                {"registration": "123", "templates_count": 1},
            ]
            resultado = sincronizar_biometrias_funcionario_relogio(
                funcionario,
                loja,
                biometrias,
            )

        self.assertTrue(resultado["success"])
        self.assertTrue(resultado["biometrias_enviadas"])
        equipamento.update_users.assert_called_once_with(
            users=[{
                "pis": 12345678901,
                "templates": biometrias,
            }],
            mode=0,
        )


if __name__ == "__main__":
    unittest.main()
