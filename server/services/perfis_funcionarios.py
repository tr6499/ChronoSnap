import json
from types import SimpleNamespace


CAMPOS_PERFIL_EMPRESA = (
    "nome",
    "matricula",
    "ativo",
    "administrador",
    "codigo",
    "rfid",
    "bars",
    "biometrias",
)


def inicializar_perfil_empresa(relacionamento, funcionario):
    for campo in CAMPOS_PERFIL_EMPRESA:
        setattr(relacionamento, campo, getattr(funcionario, campo))
    relacionamento.perfil_inicializado = True


def criar_perfil_funcionario(funcionario, relacionamento):
    perfil_inicializado = bool(
        relacionamento and relacionamento.perfil_inicializado
    )
    valores = {
        campo: (
            getattr(relacionamento, campo)
            if perfil_inicializado
            else getattr(funcionario, campo)
        )
        for campo in CAMPOS_PERFIL_EMPRESA
    }
    perfil = SimpleNamespace(
        id=funcionario.id,
        cpf=funcionario.cpf,
        pis=funcionario.pis,
        identificador_afd=funcionario.identificador_afd,
        **valores,
    )
    try:
        perfil.quantidade_biometrias = len(
            json.loads(perfil.biometrias or "[]")
        )
    except (TypeError, ValueError):
        perfil.quantidade_biometrias = 0
    return perfil


def salvar_perfil_empresa(relacionamento, perfil):
    for campo in CAMPOS_PERFIL_EMPRESA:
        setattr(relacionamento, campo, getattr(perfil, campo))
    relacionamento.perfil_inicializado = True
