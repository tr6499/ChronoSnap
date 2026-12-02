import json
from pathlib import Path
from urllib.parse import quote_plus

from fastapi import APIRouter, Form, Request, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from database import SessionLocal

from models import (
    Funcionario,
    FuncionarioLoja,
    Loja,
    UsuarioRelogio
)

from services.idclass import IDClass
from services.perfis_funcionarios import (
    criar_perfil_funcionario,
    inicializar_perfil_empresa,
    salvar_perfil_empresa,
)


BASE_DIR = Path(__file__).resolve().parent.parent

templates = Jinja2Templates(
    directory=str(BASE_DIR / "templates")
)

router = APIRouter()


def _proximo_identificador(
    campo,
    loja_id=None,
    valores_reservados=()
):
    db = SessionLocal()

    try:
        valores = list(valores_reservados)
        modelos = (
            (
                (FuncionarioLoja, FuncionarioLoja.loja_id == loja_id),
                (UsuarioRelogio, UsuarioRelogio.loja_id == loja_id),
            )
            if loja_id is not None
            else (
                (Funcionario, None),
                (UsuarioRelogio, None),
            )
        )
        for modelo, filtro in modelos:
            coluna = getattr(modelo, campo)
            consulta = db.query(coluna)
            if filtro is not None:
                consulta = consulta.filter(filtro)
            valores.extend(
                valor
                for (valor,) in consulta.all()
                if valor is not None
            )

        numeros = []
        for valor in valores:
            try:
                numeros.append(int(str(valor)))
            except (TypeError, ValueError):
                continue

        candidato = max(numeros, default=0) + 1
        usados = {str(valor) for valor in valores}
        while str(candidato) in usados:
            candidato += 1

        return candidato
    finally:
        db.close()


def _garantir_identificadores(funcionario, loja_id=None):
    if (
        funcionario.codigo is None
        or not _identificador_disponivel(
            funcionario,
            "codigo",
            funcionario.codigo,
            loja_id
        )
    ):
        funcionario.codigo = None
        funcionario.codigo = _proximo_identificador("codigo", loja_id)

    if (
        funcionario.rfid is None
        or not _identificador_disponivel(
            funcionario,
            "rfid",
            funcionario.rfid,
            loja_id
        )
    ):
        funcionario.rfid = None
        funcionario.rfid = _proximo_identificador("rfid", loja_id)

    if (
        not funcionario.bars
        or not _identificador_disponivel(
            funcionario,
            "bars",
            funcionario.bars,
            loja_id
        )
    ):
        funcionario.bars = None
        funcionario.bars = str(
            _proximo_identificador("bars", loja_id)
        )


def _identificador_disponivel(
    funcionario,
    campo,
    valor,
    loja_id=None
):
    db = SessionLocal()

    try:
        if loja_id is not None:
            funcionario_existente = db.query(FuncionarioLoja).filter(
                FuncionarioLoja.loja_id == loja_id,
                getattr(FuncionarioLoja, campo) == valor,
                FuncionarioLoja.funcionario_id != funcionario.id
            ).first()
        else:
            funcionario_existente = db.query(Funcionario).filter(
                getattr(Funcionario, campo) == valor,
                Funcionario.id != funcionario.id
            ).first()

        if funcionario_existente:
            return False

        usuario_existente_query = db.query(UsuarioRelogio).filter(
            getattr(UsuarioRelogio, campo) == valor,
            UsuarioRelogio.numero_cracha != str(funcionario.matricula)
        )
        if loja_id is not None:
            usuario_existente_query = usuario_existente_query.filter(
                UsuarioRelogio.loja_id == loja_id
            )
        usuario_existente = usuario_existente_query.first()

        return usuario_existente is None
    finally:
        db.close()


def _inteiro_opcional(valor, nome):
    valor = str(valor or "").strip()
    if not valor:
        return None

    try:
        return int(valor)
    except ValueError as erro:
        raise HTTPException(
            status_code=400,
            detail=f"{nome} deve conter apenas números."
        ) from erro


def _normalizar_cpf_relogio(cpf):
    digitos = "".join(
        caractere for caractere in str(cpf)
        if caractere.isdigit()
    )
    if not digitos or len(digitos) > 11:
        return digitos
    return digitos.zfill(11)


# ============================================================
# SINCRONIZA FUNCIONÁRIO COM UM RELÓGIO
# ============================================================

def sincronizar_funcionario_relogio(
    funcionario,
    loja,
    operacao,
    enviar_biometrias=True,
    codigo_gerado=False
):

    equipamento = None

    biometrias = []
    if enviar_biometrias and funcionario.biometrias:
        try:
            biometrias = json.loads(funcionario.biometrias)
        except (TypeError, ValueError):
            biometrias = []

    try:

        layout = (
            loja.afd_layout or "legado"
        ).lower().strip()

        # ----------------------------------------------------
        # DEFINIR MODO
        # ----------------------------------------------------

        if layout in ("671", "portaria671"):
            mode = 671
            identificador_chave = "cpf"
            identificador = funcionario.cpf
        else:
            mode = 0
            identificador_chave = "pis"
            identificador = funcionario.pis

        if operacao != "excluir" and not identificador:
            descricao = "CPF" if mode == 671 else "PIS"
            raise Exception(
                f"Funcionário não possui {descricao} "
                f"para o modo {'Portaria 671' if mode == 671 else 'Legado'}."
            )

        # ----------------------------------------------------
        # CONECTAR
        # ----------------------------------------------------

        equipamento = IDClass(
            loja.ip,
            username=loja.usuario or "admin",
            password=loja.senha or "7070",
            timeout=30
        )

        equipamento.login_device()

        usuario_existente = equipamento.get_user_for_sync(
            registration=funcionario.matricula,
            cpf=funcionario.cpf,
            pis=funcionario.pis,
            mode=mode
        )

        if usuario_existente:
            identificador_relogio = usuario_existente.get(
                identificador_chave
            )
            if identificador_relogio is not None:
                if identificador_chave == "cpf":
                    funcionario.cpf = _normalizar_cpf_relogio(
                        identificador_relogio
                    )
                else:
                    funcionario.pis = str(identificador_relogio)

            for atributo, chave in (
                ("codigo", "code"),
                ("rfid", "rfid"),
                ("bars", "bars"),
            ):
                valor = usuario_existente.get(chave)
                if (
                    valor is not None
                    and str(valor).strip()
                    and _identificador_disponivel(
                        funcionario,
                        atributo,
                        valor,
                        loja.id
                    )
                ):
                    setattr(funcionario, atributo, valor)

        if operacao != "excluir":
            _garantir_identificadores(funcionario, loja.id)

        gerar_codigo_no_relogio = False
        if (
            operacao in ("adicionar", "atualizar")
            and not usuario_existente
            and funcionario.codigo is not None
        ):
            usuarios_relogio = equipamento.load_all_users(mode=mode)
            codigos_relogio = []
            for usuario in usuarios_relogio:
                try:
                    codigos_relogio.append(
                        int(str(usuario.get("code")).strip())
                    )
                except (TypeError, ValueError):
                    continue

            codigo_atual = int(str(funcionario.codigo).strip())
            if codigo_atual in codigos_relogio:
                if not codigo_gerado and operacao != "atualizar":
                    raise ValueError(
                        f"O Code {codigo_atual} já está cadastrado "
                        "neste relógio. Informe outro código."
                    )
                gerar_codigo_no_relogio = True

        # ----------------------------------------------------
        # OPERAÇÃO
        # ----------------------------------------------------

        if operacao in ("adicionar", "atualizar"):
            if usuario_existente:
                templates_para_atualizar = None
                if enviar_biometrias and biometrias:
                    try:
                        quantidade_biometrias = int(
                            usuario_existente.get("templates_count")
                        )
                    except (TypeError, ValueError) as erro:
                        raise ValueError(
                            "O relógio não informou quantas biometrias "
                            "possui; envio cancelado para evitar duplicação."
                        ) from erro

                    if quantidade_biometrias < 0:
                        raise ValueError(
                            "O relógio retornou uma quantidade inválida "
                            "de biometrias; envio cancelado para evitar "
                            "duplicação."
                        )

                    if quantidade_biometrias == 0:
                        templates_para_atualizar = biometrias

                resposta = equipamento.atualizar_usuario(
                    nome=funcionario.nome,
                    matricula=funcionario.matricula,
                    cpf=funcionario.cpf,
                    pis=funcionario.pis,
                    codigo=funcionario.codigo,
                    rfid=funcionario.rfid,
                    bars=funcionario.bars,
                    admin=funcionario.administrador,
                    mode=mode,
                    templates=templates_para_atualizar
                )
                if templates_para_atualizar:
                    usuario_atualizado = equipamento.get_user_for_sync(
                        registration=funcionario.matricula,
                        cpf=funcionario.cpf,
                        pis=funcionario.pis,
                        mode=mode
                    )
                    try:
                        quantidade_confirmada = int(
                            usuario_atualizado.get("templates_count")
                        )
                    except (AttributeError, TypeError, ValueError) as erro:
                        raise ValueError(
                            "Não foi possível confirmar no relógio o envio "
                            "das biometrias."
                        ) from erro

                    if quantidade_confirmada != len(
                        templates_para_atualizar
                    ):
                        raise ValueError(
                            "O relógio confirmou "
                            f"{quantidade_confirmada} de "
                            f"{len(templates_para_atualizar)} biometrias."
                        )

                    mensagem = (
                        "Funcionário atualizado e biometrias ausentes "
                        "enviadas ao relógio."
                    )
                else:
                    mensagem = (
                        "Funcionário já existia e foi atualizado no relógio."
                        if operacao == "adicionar"
                        else "Funcionário atualizado no relógio."
                    )
            else:
                resposta = equipamento.cadastrar_usuario(
                    nome=funcionario.nome,
                    matricula=funcionario.matricula,
                    cpf=funcionario.cpf,
                    pis=funcionario.pis,
                    codigo=(
                        None
                        if gerar_codigo_no_relogio
                        else funcionario.codigo
                    ),
                    rfid=funcionario.rfid,
                    bars=funcionario.bars,
                    admin=funcionario.administrador,
                    templates=biometrias,
                    mode=mode
                )
                mensagem = "Funcionário cadastrado no relógio."
                if gerar_codigo_no_relogio:
                    usuario_cadastrado = equipamento.get_user_for_sync(
                        registration=funcionario.matricula,
                        cpf=funcionario.cpf,
                        pis=funcionario.pis,
                        mode=mode
                    )
                    codigo_relogio = (
                        usuario_cadastrado.get("code")
                        if usuario_cadastrado
                        else None
                    )
                    try:
                        funcionario.codigo = int(
                            str(codigo_relogio).strip()
                        )
                    except (TypeError, ValueError) as erro:
                        raise ValueError(
                            "O relógio não retornou o Code gerado "
                            "para confirmar o cadastro."
                        ) from erro

        elif operacao == "excluir":

            if not usuario_existente:
                return {
                    "success": True,
                    "loja_id": loja.id,
                    "loja": loja.numero,
                    "nome": loja.nome,
                    "layout": layout,
                    "mode": mode,
                    "operacao": operacao,
                    "mensagem": "Funcionário já não estava cadastrado no relógio."
                }

            resposta = equipamento.excluir_usuario(
                matricula=funcionario.matricula,
                cpf=funcionario.cpf,
                pis=funcionario.pis,
                mode=mode
            )

            if not resposta.get("success"):

                raise Exception(
                    resposta.get(
                        "mensagem",
                        "Funcionário não encontrado no relógio."
                    )
                )

            mensagem = "Funcionário removido do relógio."

        else:

            raise Exception(
                f"Operação inválida: {operacao}"
            )

        return {
            "success": True,
            "loja_id": loja.id,
            "loja": loja.numero,
            "nome": loja.nome,
            "layout": layout,
            "mode": mode,
            "operacao": operacao,
            "mensagem": mensagem,
            "resposta": resposta
        }

    except Exception as e:

        return {
            "success": False,
            "loja_id": loja.id,
            "loja": loja.numero,
            "nome": loja.nome,
            "layout":
                loja.afd_layout or "legado",
            "operacao": operacao,
            "mensagem": str(e)
        }

    finally:

        if equipamento:

            try:
                equipamento.logout()
            except Exception:
                pass


def sincronizar_biometrias_funcionario_relogio(
    funcionario,
    loja,
    biometrias
):
    equipamento = None
    try:
        layout = (loja.afd_layout or "legado").lower().strip()
        if layout in ("671", "portaria671"):
            mode = 671
            identificador_chave = "cpf"
            identificador = _normalizar_cpf_relogio(funcionario.cpf)
            if len(identificador) != 11:
                raise ValueError("CPF inválido para localizar o usuário no relógio.")
        else:
            mode = 0
            identificador_chave = "pis"
            identificador = "".join(
                caractere
                for caractere in str(funcionario.pis or "")
                if caractere.isdigit()
            )
            if not identificador:
                raise ValueError("PIS inválido para localizar o usuário no relógio.")

        if not isinstance(biometrias, list) or not biometrias:
            raise ValueError("Nenhuma biometria disponível para envio.")

        equipamento = IDClass(
            loja.ip,
            username=loja.usuario or "admin",
            password=loja.senha or "7070",
            timeout=30
        )
        equipamento.login_device()
        usuario = equipamento.get_user_for_sync(
            registration=funcionario.matricula,
            cpf=funcionario.cpf,
            pis=funcionario.pis,
            mode=mode
        )
        if not usuario:
            raise ValueError(
                "Funcionário não encontrado no relógio; "
                "biometrias não foram alteradas."
            )

        try:
            quantidade_atual = int(usuario.get("templates_count"))
        except (TypeError, ValueError) as erro:
            raise ValueError(
                "O relógio não informou quantas biometrias possui; "
                "envio cancelado para evitar duplicação."
            ) from erro
        if quantidade_atual < 0:
            raise ValueError("O relógio retornou uma quantidade inválida de biometrias.")
        if quantidade_atual:
            return {
                "success": True,
                "biometrias_enviadas": False,
                "loja_id": loja.id,
                "loja": loja.numero,
                "nome": loja.nome,
                "mensagem": (
                    f"O relógio já possui {quantidade_atual} biometria(s); "
                    "nenhuma foi alterada."
                )
            }

        equipamento.update_users(
            users=[{
                identificador_chave: int(identificador),
                "templates": biometrias
            }],
            mode=mode
        )
        usuario_atualizado = equipamento.get_user_for_sync(
            registration=funcionario.matricula,
            cpf=funcionario.cpf,
            pis=funcionario.pis,
            mode=mode
        )
        try:
            quantidade_confirmada = int(
                usuario_atualizado.get("templates_count")
            )
        except (AttributeError, TypeError, ValueError) as erro:
            raise ValueError(
                "Não foi possível confirmar no relógio o envio das biometrias."
            ) from erro
        if quantidade_confirmada != len(biometrias):
            raise ValueError(
                f"O relógio confirmou {quantidade_confirmada} de "
                f"{len(biometrias)} biometrias."
            )

        return {
            "success": True,
            "biometrias_enviadas": True,
            "loja_id": loja.id,
            "loja": loja.numero,
            "nome": loja.nome,
            "mensagem": "Biometrias enviadas sem alterar os demais dados."
        }
    except Exception as erro:
        return {
            "success": False,
            "biometrias_enviadas": False,
            "loja_id": loja.id,
            "loja": loja.numero,
            "nome": loja.nome,
            "mensagem": str(erro)
        }
    finally:
        if equipamento:
            try:
                equipamento.logout()
            except Exception:
                pass


# ============================================================
# LISTAGEM
# ============================================================

@router.get("/funcionarios")
async def funcionarios_page(
    request: Request,
    loja_id: str | None = None,
    busca: str | None = None
):

    db: Session = SessionLocal()

    try:

        todas_empresas = loja_id == "todas"
        loja_id = int(loja_id) if loja_id and loja_id.isdigit() else None

        lojas = (
            db.query(Loja)
            .order_by(Loja.numero)
            .all()
        )
        lojas_por_id = {
            loja.id: loja
            for loja in lojas
        }

        funcionarios = []
        busca = (busca or "").strip()

        if busca:
            loja_id = None

        if loja_id is not None or busca or todas_empresas:

            query = db.query(Funcionario, FuncionarioLoja).outerjoin(
                FuncionarioLoja,
                Funcionario.id == FuncionarioLoja.funcionario_id
            )

            if loja_id is not None:
                query = query.filter(
                    FuncionarioLoja.loja_id == loja_id
                )

            if busca:
                termo = f"%{busca}%"
                documento = busca.replace(".", "").replace("-", "").replace("/", "").replace(" ", "")
                documento_termo = f"%{documento}%"
                cpf_sem_mascara = func.replace(
                    func.replace(
                        func.replace(
                            func.replace(Funcionario.cpf, ".", ""),
                            "-", ""
                        ),
                        "/", ""
                    ),
                    " ", ""
                )
                pis_sem_mascara = func.replace(
                    func.replace(
                        func.replace(
                            func.replace(Funcionario.pis, ".", ""),
                            "-", ""
                        ),
                        "/", ""
                    ),
                    " ", ""
                )
                query = query.filter(
                    or_(
                        func.coalesce(
                            FuncionarioLoja.matricula,
                            Funcionario.matricula
                        ).ilike(termo),
                        func.coalesce(
                            FuncionarioLoja.nome,
                            Funcionario.nome
                        ).ilike(termo),
                        Funcionario.cpf.ilike(termo),
                        Funcionario.pis.ilike(termo),
                        cpf_sem_mascara.ilike(documento_termo),
                        pis_sem_mascara.ilike(documento_termo)
                    )
                )

            registros = (
                query
                .order_by(
                    FuncionarioLoja.nome,
                    FuncionarioLoja.matricula
                )
                .all()
            )
            if loja_id is not None:
                funcionarios = []
                for funcionario, relacionamento in registros:
                    if not relacionamento:
                        continue
                    perfil = criar_perfil_funcionario(
                        funcionario,
                        relacionamento
                    )
                    perfil.loja_id = relacionamento.loja_id
                    loja = lojas_por_id.get(relacionamento.loja_id)
                    perfil.loja_numero = loja.numero if loja else None
                    funcionarios.append(perfil)
                funcionarios.sort(
                    key=lambda funcionario: (
                        str(funcionario.nome or "").casefold(),
                        str(funcionario.matricula or "").casefold()
                    )
                )
            else:
                funcionarios_por_id = {
                    funcionario.id: funcionario
                    for funcionario, _ in registros
                }
                funcionarios = sorted(
                    funcionarios_por_id.values(),
                    key=lambda funcionario: str(
                        funcionario.nome or ""
                    ).casefold()
                )
                for funcionario in funcionarios:
                    funcionario.loja_id = None
                    funcionario.loja_numero = None

        funcionarios_lojas = {}
        for funcionario in funcionarios:
            relacionamentos = db.query(FuncionarioLoja).filter(
                FuncionarioLoja.funcionario_id == funcionario.id
            ).all()
            funcionarios_lojas[funcionario.id] = [
                lojas_por_id[relacionamento.loja_id]
                for relacionamento in relacionamentos
                if relacionamento.loja_id in lojas_por_id
            ]

        return templates.TemplateResponse(
            request=request,
            name="funcionarios.html",
            context={
                "funcionarios": funcionarios,
                "lojas": lojas,
                "loja_id": loja_id,
                "todas_empresas": todas_empresas,
                "busca": busca or "",
                "funcionarios_lojas": funcionarios_lojas,
                "total_funcionarios": len(funcionarios),
                "total_funcionarios_ativos": sum(
                    1 for funcionario in funcionarios
                    if funcionario.ativo
                ),
                "total_funcionarios_inativos": sum(
                    1 for funcionario in funcionarios
                    if not funcionario.ativo
                )
            }
        )

    finally:

        db.close()


# ============================================================
# PÁGINA DE CADASTRO
# ============================================================

@router.get("/funcionarios/novo")
async def novo_funcionario_page(
    request: Request
):

    db: Session = SessionLocal()

    try:

        lojas = (
            db.query(Loja)
            .order_by(Loja.numero)
            .all()
        )

        return templates.TemplateResponse(
            request=request,
            name="funcionario_novo.html",
            context={
                "lojas": lojas
            }
        )

    finally:

        db.close()


# ============================================================
# ADICIONAR FUNCIONÁRIO
# ============================================================

@router.post("/funcionarios")
async def adicionar_funcionario(

    matricula: str = Form(...),
    nome: str = Form(...),
    pis: str = Form(""),
    cpf: str = Form(""),
    codigo: str = Form(""),
    rfid: str = Form(""),
    bars: str = Form(""),
    ativo: str = Form("true"),
    administrador: str = Form("false"),
    enviar_biometrias: str = Form("true"),
    lojas: list[int] = Form([])

):

    db: Session = SessionLocal()

    try:

        matricula = matricula.strip()
        nome = nome.strip()
        pis = pis.strip() or None
        cpf = cpf.strip() or None
        codigo = _inteiro_opcional(codigo, "Code")
        rfid = _inteiro_opcional(rfid, "RFID")
        bars = bars.strip() or None

        lojas_selecionadas = (
            db.query(Loja)
            .filter(Loja.id.in_(lojas))
            .all()
            if lojas
            else []
        )
        duplicado = any(
            db.query(FuncionarioLoja)
            .filter(
                FuncionarioLoja.loja_id == loja.id,
                FuncionarioLoja.matricula == matricula
            )
            .first()
            for loja in lojas_selecionadas
        )
        if not lojas_selecionadas:
            duplicado = (
                db.query(Funcionario)
                .filter(Funcionario.matricula == matricula)
                .first()
                is not None
            )

        if duplicado:

            raise HTTPException(
                status_code=400,
                detail=(
                    "Já existe funcionário com essa matrícula "
                    "em uma das empresas selecionadas."
                )
            )

        funcionario = Funcionario(
            matricula=matricula,
            nome=nome,
            pis=pis,
            cpf=cpf,
            ativo=(ativo == "true"),
            administrador=(administrador == "true")
            ,
            biometrias=None,
            codigo=codigo,
            rfid=rfid,
            bars=bars
        )

        db.add(funcionario)

        db.flush()

        _garantir_identificadores(funcionario)

        relacionamentos = {}
        for loja in lojas_selecionadas:
            relacionamento = FuncionarioLoja(
                funcionario_id=funcionario.id,
                loja_id=loja.id
            )
            inicializar_perfil_empresa(relacionamento, funcionario)
            db.add(relacionamento)
            relacionamentos[loja.id] = relacionamento

        resultados = []

        for loja in lojas_selecionadas:
            relacionamento = relacionamentos[loja.id]
            perfil = criar_perfil_funcionario(
                funcionario,
                relacionamento
            )
            resultado = sincronizar_funcionario_relogio(
                    perfil,
                    loja,
                    "adicionar",
                    enviar_biometrias=(enviar_biometrias == "true"),
                    codigo_gerado=(
                        codigo is None
                        or funcionario.codigo != codigo
                    )
            )
            salvar_perfil_empresa(relacionamento, perfil)
            resultados.append(resultado)

        falhas = [
            resultado
            for resultado in resultados
            if not resultado["success"]
        ]

        if falhas:

            detalhes = " | ".join(
                f"Loja {resultado['loja']:02d}: "
                f"{resultado['mensagem']}"
                for resultado in falhas
            )

            db.rollback()

            return RedirectResponse(
                url=(
                    "/funcionarios"
                    "?erro=Funcionário não foi cadastrado. "
                    "Falha na sincronização. "
                    f"{detalhes}"
                ),
                status_code=303
            )

        db.commit()

        return RedirectResponse(
            url=(
                "/funcionarios"
                "?sucesso=Funcionário cadastrado "
                "e sincronizado com os relógios."
            ),
            status_code=303
        )

    except:

        db.rollback()

        raise

    finally:

        db.close()


# ============================================================
# EDITAR
# ============================================================

@router.get(
    "/funcionarios/{funcionario_id}/editar"
)
async def editar_funcionario(
    request: Request,
    funcionario_id: int,
    loja_id: int | None = None
):

    db: Session = SessionLocal()

    try:

        funcionario = (
            db.query(Funcionario)
            .filter(
                Funcionario.id == funcionario_id
            )
            .first()
        )

        if not funcionario:

            raise HTTPException(
                status_code=404,
                detail="Funcionário não encontrado."
            )

        lojas = (
            db.query(Loja)
            .order_by(Loja.numero)
            .all()
        )

        relacionamentos = (
            db.query(FuncionarioLoja)
            .filter(
                FuncionarioLoja.funcionario_id == funcionario.id
            )
            .all()
        )

        relacionamentos_por_loja = {
            relacionamento.loja_id: relacionamento
            for relacionamento in relacionamentos
        }
        if loja_id is None:
            lojas_relacionadas = [
                loja
                for loja in lojas
                if loja.id in relacionamentos_por_loja
            ]
            loja_id = (
                lojas_relacionadas[0].id
                if lojas_relacionadas
                else (lojas[0].id if lojas else None)
            )
        elif not any(loja.id == loja_id for loja in lojas):
            raise HTTPException(
                status_code=404,
                detail="Empresa não encontrada."
            )

        relacionamento_selecionado = relacionamentos_por_loja.get(
            loja_id
        )
        perfil_funcionario = criar_perfil_funcionario(
            funcionario,
            relacionamento_selecionado
        )

        lojas_selecionadas = {
            relacionamento.loja_id
            for relacionamento in relacionamentos
        }
        todas_lojas_selecionadas = bool(lojas) and all(
            loja.id in lojas_selecionadas
            for loja in lojas
        )

        return templates.TemplateResponse(
            request=request,
            name="funcionario_editar.html",
            context={
                "funcionario": funcionario,
                "perfil_funcionario": perfil_funcionario,
                "lojas": lojas,
                "loja_edicao_id": loja_id,
                "lojas_selecionadas":
                    lojas_selecionadas,
                "todas_lojas_selecionadas":
                    todas_lojas_selecionadas
            }
        )

    finally:

        db.close()


# ============================================================
# SALVAR EDIÇÃO
# ============================================================

# ============================================================
# SALVAR EDIÇÃO E SINCRONIZAR RELÓGIOS
# ============================================================

# ============================================================
# SALVAR EDIÇÃO E SINCRONIZAR RELÓGIOS
# ============================================================

@router.post(
    "/funcionarios/{funcionario_id}/editar"
)
async def salvar_funcionario(

    funcionario_id: int,

    loja_edicao: int = Form(...),
    matricula: str = Form(...),
    nome: str = Form(...),
    pis: str = Form(""),
    cpf: str = Form(""),
    codigo: str = Form(""),
    rfid: str = Form(""),
    bars: str = Form(""),
    ativo: str = Form("true"),
    administrador: str = Form("false"),
    enviar_biometrias: str = Form("true"),
    lojas: list[int] = Form([])

):

    db: Session = SessionLocal()

    resultados = []

    try:

        # ====================================================
        # BUSCAR FUNCIONÁRIO
        # ====================================================

        funcionario = (
            db.query(Funcionario)
            .filter(
                Funcionario.id == funcionario_id
            )
            .first()
        )

        if not funcionario:

            raise HTTPException(
                status_code=404,
                detail="Funcionário não encontrado."
            )

        # ====================================================
        # GUARDAR ESTADO ATUAL
        # ====================================================

        relacionamentos_antigos = (
            db.query(FuncionarioLoja)
            .filter(
                FuncionarioLoja.funcionario_id
                == funcionario.id
            )
            .all()
        )
        relacionamentos_por_loja = {
            relacionamento.loja_id: relacionamento
            for relacionamento in relacionamentos_antigos
        }

        lojas_antigas = {
            relacionamento.loja_id
            for relacionamento in relacionamentos_antigos
        }
        lojas_novas = set(lojas)
        lojas_disponiveis = {
            loja.id
            for loja in db.query(Loja.id).all()
        }
        if loja_edicao not in lojas_disponiveis:
            raise HTTPException(
                status_code=400,
                detail="Empresa selecionada não existe."
            )
        if loja_edicao not in lojas_novas:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Mantenha a empresa selecionada marcada "
                    "na lista de empresas."
                )
            )
        if not lojas_novas.issubset(lojas_disponiveis):
            raise HTTPException(
                status_code=400,
                detail="Uma ou mais empresas selecionadas não existem."
            )

        lojas_para_adicionar = (
            lojas_novas - lojas_antigas
        )
        lojas_para_excluir = (
            lojas_antigas - lojas_novas
        )

        perfis_antigos = {
            loja_id: criar_perfil_funcionario(
                funcionario,
                relacionamento
            )
            for loja_id, relacionamento
            in relacionamentos_por_loja.items()
        }
        cpf_novo = cpf.strip() or None
        pis_novo = pis.strip() or None
        identificadores_alterados = (
            funcionario.cpf != cpf_novo
            or funcionario.pis != pis_novo
        )

        funcionario.cpf = cpf_novo
        funcionario.pis = pis_novo
        perfil_novo = criar_perfil_funcionario(
            funcionario,
            relacionamentos_por_loja.get(loja_edicao)
        )
        perfil_novo.matricula = matricula.strip()
        perfil_novo.nome = nome.strip()
        perfil_novo.codigo = _inteiro_opcional(codigo, "Code")
        perfil_novo.rfid = _inteiro_opcional(rfid, "RFID")
        perfil_novo.bars = bars.strip() or None
        perfil_novo.ativo = ativo == "true"
        perfil_novo.administrador = administrador == "true"

        duplicado = db.query(FuncionarioLoja).filter(
            FuncionarioLoja.loja_id == loja_edicao,
            FuncionarioLoja.matricula == perfil_novo.matricula,
            FuncionarioLoja.funcionario_id != funcionario.id
        ).first()
        if duplicado:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Já existe funcionário com essa matrícula "
                    "na empresa selecionada."
                )
            )

        _garantir_identificadores(perfil_novo, loja_edicao)

        perfil_edicao_anterior = perfis_antigos.get(loja_edicao)
        perfil_edicao_alterado = (
            perfil_edicao_anterior is None
            or any(
                getattr(perfil_edicao_anterior, campo)
                != getattr(perfil_novo, campo)
                for campo in (
                    "nome",
                    "matricula",
                    "ativo",
                    "administrador",
                    "codigo",
                    "rfid",
                    "bars",
                )
            )
        )

        relacionamentos = dict(relacionamentos_por_loja)
        for loja_id in lojas_para_adicionar:
            relacionamento = FuncionarioLoja(
                funcionario_id=funcionario.id,
                loja_id=loja_id
            )
            inicializar_perfil_empresa(relacionamento, perfil_novo)
            db.add(relacionamento)
            relacionamentos[loja_id] = relacionamento

        relacionamento_alvo = relacionamentos.get(loja_edicao)
        if relacionamento_alvo is None:
            relacionamento_alvo = FuncionarioLoja(
                funcionario_id=funcionario.id,
                loja_id=loja_edicao
            )
            db.add(relacionamento_alvo)
            relacionamentos[loja_edicao] = relacionamento_alvo
        salvar_perfil_empresa(relacionamento_alvo, perfil_novo)

        biometrias_para_enviar = []
        if enviar_biometrias == "true":
            biometrias_serializadas = (
                perfil_novo.biometrias or funcionario.biometrias
            )
            if biometrias_serializadas:
                try:
                    biometrias_para_enviar = json.loads(
                        biometrias_serializadas
                    )
                except (TypeError, ValueError) as erro:
                    raise ValueError(
                        "As biometrias salvas do funcionário são inválidas."
                    ) from erro
                if not isinstance(biometrias_para_enviar, list):
                    raise ValueError(
                        "As biometrias salvas do funcionário têm formato inválido."
                    )
                if biometrias_para_enviar and not funcionario.biometrias:
                    funcionario.biometrias = json.dumps(
                        biometrias_para_enviar
                    )

        lojas_para_atualizar = set()
        if loja_edicao in lojas_antigas and perfil_edicao_alterado:
            lojas_para_atualizar.add(loja_edicao)
        if identificadores_alterados:
            lojas_para_atualizar.update(
                lojas_antigas & lojas_novas
            )

        for loja_id in lojas_para_atualizar | lojas_para_adicionar:

            loja = (
                db.query(Loja)
                .filter(
                    Loja.id == loja_id
                )
                .first()
            )

            if not loja:
                continue

            relacionamento = relacionamentos[loja_id]
            perfil = (
                perfil_novo
                if loja_id == loja_edicao
                else criar_perfil_funcionario(
                    funcionario,
                    relacionamento
                )
            )
            resultado = sincronizar_funcionario_relogio(
                perfil,
                loja,
                (
                    "adicionar"
                    if loja_id in lojas_para_adicionar
                    else "atualizar"
                ),
                enviar_biometrias=(enviar_biometrias == "true")
            )
            salvar_perfil_empresa(relacionamento, perfil)
            resultados.append(resultado)

        if biometrias_para_enviar:
            lojas_existentes_marcadas = (
                lojas_antigas & lojas_novas
            ) - {loja_edicao}
            for loja_id in lojas_existentes_marcadas:
                loja = (
                    db.query(Loja)
                    .filter(Loja.id == loja_id)
                    .first()
                )
                if not loja:
                    continue

                relacionamento = relacionamentos[loja_id]
                perfil_destino = criar_perfil_funcionario(
                    funcionario,
                    relacionamento
                )
                resultado = sincronizar_biometrias_funcionario_relogio(
                    perfil_destino,
                    loja,
                    biometrias_para_enviar
                )
                if resultado["success"] and resultado["biometrias_enviadas"]:
                    relacionamento.biometrias = json.dumps(
                        biometrias_para_enviar
                    )
                resultados.append(resultado)

        for loja_id in lojas_para_excluir:

            loja = (
                db.query(Loja)
                .filter(
                    Loja.id == loja_id
                )
                .first()
            )

            if not loja:
                continue

            perfil_antigo = perfis_antigos[loja_id]
            resultado = sincronizar_funcionario_relogio(
                perfil_antigo,
                loja,
                "excluir"
            )
            resultados.append(resultado)

        for loja_id in lojas_para_excluir:
            relacionamento = relacionamentos_por_loja.get(loja_id)
            if relacionamento:
                db.delete(relacionamento)

        if lojas_para_excluir:
            db.flush()

        db.commit()

        falhas = [
            resultado
            for resultado in resultados
            if not resultado["success"]
        ]
        if falhas:
            detalhes = " | ".join(
                f"Empresa {resultado['loja']:02d} ({resultado['nome']}): "
                f"{resultado['mensagem']}"
                for resultado in falhas
            )
            mensagem = (
                "Alterações salvas; falha ao sincronizar alguns relógios. "
                "Confira a conexão e tente atualizar esses relógios novamente. "
                + detalhes
            )
            return RedirectResponse(
                url=f"/funcionarios?erro={quote_plus(mensagem)}",
                status_code=303
            )

        return RedirectResponse(
            url=(
                "/funcionarios"
                "?sucesso=Funcionário+sincronizado+com+sucesso."
            ),
            status_code=303
        )

    except HTTPException:

        db.rollback()
        raise

    except Exception as e:

        db.rollback()

        raise HTTPException(
            status_code=500,
            detail=str(e)
        )

    finally:

        db.close()
        
async def salvar_funcionario(

    funcionario_id: int,

    matricula: str = Form(...),
    nome: str = Form(...),
    pis: str = Form(""),
    cpf: str = Form(""),
    ativo: str = Form("true"),
    administrador: str = Form("false"),
    lojas: list[int] = Form([])

):

    db: Session = SessionLocal()

    resultados = []

    try:

        # ====================================================
        # BUSCAR FUNCIONÁRIO
        # ====================================================

        funcionario = (
            db.query(Funcionario)
            .filter(
                Funcionario.id == funcionario_id
            )
            .first()
        )

        if not funcionario:

            raise HTTPException(
                status_code=404,
                detail="Funcionário não encontrado."
            )

        # ====================================================
        # GUARDAR LOJAS ANTIGAS
        # ====================================================

        relacionamentos_antigos = (
            db.query(FuncionarioLoja)
            .filter(
                FuncionarioLoja.funcionario_id
                == funcionario.id
            )
            .all()
        )

        lojas_antigas = {
            relacionamento.loja_id
            for relacionamento in relacionamentos_antigos
        }

        lojas_novas = set(lojas)

        # ====================================================
        # IDENTIFICAR ALTERAÇÕES
        # ====================================================

        lojas_para_atualizar = (
            lojas_antigas & lojas_novas
        )

        lojas_para_adicionar = (
            lojas_novas - lojas_antigas
        )

        lojas_para_excluir = (
            lojas_antigas - lojas_novas
        )

        # ====================================================
        # GUARDAR DADOS ANTIGOS
        # ====================================================

        matricula_antiga = funcionario.matricula
        pis_antigo = funcionario.pis
        cpf_antigo = funcionario.cpf
        nome_antigo = funcionario.nome

        # ====================================================
        # ATUALIZAR BANCO
        # ====================================================

        funcionario.matricula = matricula.strip()
        funcionario.nome = nome.strip()
        funcionario.pis = pis.strip() or None
        funcionario.cpf = cpf.strip() or None
        funcionario.ativo = ativo == "true"
        funcionario.administrador = administrador == "true"

        db.commit()

        # ====================================================
        # ATUALIZAR RELÓGIOS EXISTENTES
        # ====================================================

        for loja_id in lojas_para_atualizar:

            loja = (
                db.query(Loja)
                .filter(
                    Loja.id == loja_id
                )
                .first()
            )

            if not loja:
                continue

            resultado = sincronizar_funcionario_relogio(
                funcionario,
                loja,
                "atualizar"
            )

            resultados.append(resultado)

        # ====================================================
        # CADASTRAR NOS NOVOS RELÓGIOS
        # ====================================================

        for loja_id in lojas_para_adicionar:

            loja = (
                db.query(Loja)
                .filter(
                    Loja.id == loja_id
                )
                .first()
            )

            if not loja:
                continue

            resultado = sincronizar_funcionario_relogio(
                funcionario,
                loja,
                "adicionar"
            )

            resultados.append(resultado)

        # ====================================================
        # REMOVER DOS RELÓGIOS DESMARCADORES
        # ====================================================

        # IMPORTANTE:
        # Para remover, precisamos usar os dados antigos
        # porque a matrícula/CPF/PIS podem ter sido alterados.

        funcionario_para_exclusao = Funcionario(
            id=funcionario.id,
            matricula=matricula_antiga,
            nome=nome_antigo,
            pis=pis_antigo,
            cpf=cpf_antigo,
            ativo=funcionario.ativo,
            administrador=funcionario.administrador
        )

        for loja_id in lojas_para_excluir:

            loja = (
                db.query(Loja)
                .filter(
                    Loja.id == loja_id
                )
                .first()
            )

            if not loja:
                continue

            resultado = sincronizar_funcionario_relogio(
                funcionario_para_exclusao,
                loja,
                "excluir"
            )

            resultados.append(resultado)

        # ====================================================
        # ATUALIZAR ASSOCIAÇÕES NO BANCO
        # ====================================================

        db.query(
            FuncionarioLoja
        ).filter(
            FuncionarioLoja.funcionario_id
            == funcionario.id
        ).delete()

        for loja_id in lojas_novas:

            loja = (
                db.query(Loja)
                .filter(
                    Loja.id == loja_id
                )
                .first()
            )

            if loja:

                db.add(
                    FuncionarioLoja(
                        funcionario_id=funcionario.id,
                        loja_id=loja.id
                    )
                )

        db.commit()

        # ====================================================
        # VERIFICAR RESULTADOS
        # ====================================================

        falhas = [
            resultado
            for resultado in resultados
            if not resultado["success"]
        ]

        if falhas:

            detalhes = " | ".join(
                f"Loja {resultado['loja']:02d}: "
                f"{resultado['mensagem']}"
                for resultado in falhas
            )

            return RedirectResponse(
                url=(
                    "/funcionarios"
                    "?erro=Funcionário+salvo+no+sistema,+"
                    "mas+houve+falha+na+sincronização."
                    f"+{detalhes}"
                ),
                status_code=303
            )

        # ====================================================
        # SUCESSO
        # ====================================================

        return RedirectResponse(
            url=(
                "/funcionarios"
                "?sucesso=Funcionário+atualizado+com+sucesso+"
                "nos+relógios+e+no+sistema."
            ),
            status_code=303
        )

    except HTTPException:

        db.rollback()
        raise

    except Exception as e:

        db.rollback()

        raise HTTPException(
            status_code=500,
            detail=str(e)
        )

    finally:

        db.close()
async def salvar_funcionario(

    funcionario_id: int,

    matricula: str = Form(...),
    nome: str = Form(...),
    pis: str = Form(""),
    cpf: str = Form(""),
    ativo: str = Form("true"),
    lojas: list[int] = Form([])

):

    db: Session = SessionLocal()

    try:

        funcionario = (
            db.query(Funcionario)
            .filter(
                Funcionario.id == funcionario_id
            )
            .first()
        )

        if not funcionario:

            raise HTTPException(
                status_code=404,
                detail="Funcionário não encontrado."
            )

        funcionario.matricula = matricula.strip()
        funcionario.nome = nome.strip()
        funcionario.pis = pis.strip() or None
        funcionario.cpf = cpf.strip() or None
        funcionario.ativo = ativo == "true"

        db.query(
            FuncionarioLoja
        ).filter(
            FuncionarioLoja.funcionario_id
            == funcionario.id
        ).delete()

        for loja_id in lojas:

            loja = (
                db.query(Loja)
                .filter(
                    Loja.id == loja_id
                )
                .first()
            )

            if loja:

                db.add(
                    FuncionarioLoja(
                        funcionario_id=funcionario.id,
                        loja_id=loja.id
                    )
                )

        db.commit()

        return RedirectResponse(
            url="/funcionarios",
            status_code=303
        )

    except:

        db.rollback()

        raise

    finally:

        db.close()

# ============================================================
# EXCLUIR FUNCIONÁRIO
# ============================================================

@router.post(
    "/funcionarios/{funcionario_id}/excluir"
)
async def excluir_funcionario(
    funcionario_id: int,
    loja_id: int | None = None
):

    db: Session = SessionLocal()

    try:

        funcionario = (
            db.query(Funcionario)
            .filter(
                Funcionario.id == funcionario_id
            )
            .first()
        )

        if not funcionario:

            raise HTTPException(
                status_code=404,
                detail="Funcionário não encontrado."
            )

        if loja_id is None:
            return RedirectResponse(
                url=(
                    "/funcionarios?erro="
                    + quote_plus(
                        "Selecione uma empresa para remover o funcionário."
                    )
                ),
                status_code=303
            )

        relacionamento = (
            db.query(FuncionarioLoja)
            .filter(
                FuncionarioLoja.funcionario_id == funcionario.id,
                FuncionarioLoja.loja_id == loja_id
            )
            .first()
        )

        if not relacionamento:
            return RedirectResponse(
                url=(
                    f"/funcionarios?loja_id={loja_id}&erro="
                    + quote_plus(
                        "Funcionário não está vinculado a esta empresa."
                    )
                ),
                status_code=303
            )

        loja = (
            db.query(Loja)
            .filter(Loja.id == loja_id)
            .first()
        )
        if not loja:
            raise HTTPException(
                status_code=404,
                detail="Empresa não encontrada."
            )

        perfil = criar_perfil_funcionario(
            funcionario,
            relacionamento
        )
        resultado = sincronizar_funcionario_relogio(
            perfil,
            loja,
            "excluir"
        )

        if not resultado.get("success"):
            return RedirectResponse(
                url=(
                    f"/funcionarios?loja_id={loja_id}&erro="
                    + quote_plus(
                        "Funcionário não foi removido desta empresa. "
                        + resultado.get(
                            "mensagem",
                            "Falha ao excluir do relógio."
                        )
                    )
                ),
                status_code=303
            )

        nome = perfil.nome or funcionario.nome
        db.delete(relacionamento)
        db.commit()

        return RedirectResponse(
            url=(
                f"/funcionarios?loja_id={loja_id}&sucesso="
                + quote_plus(
                    f"Funcionário {nome} removido desta empresa; "
                    "o cadastro geral e os outros vínculos foram mantidos."
                )
            ),
            status_code=303
        )

    except HTTPException:

        db.rollback()
        raise

    except Exception as e:

        db.rollback()

        raise HTTPException(
            status_code=500,
            detail=str(e)
        )

    finally:

        db.close()


# ============================================================
# CADASTRAR FUNCIONÁRIO NOS RELÓGIOS
# ============================================================

@router.post(
    "/funcionarios/{funcionario_id}/cadastrar-relogios"
)
async def cadastrar_funcionario_relogios(
    funcionario_id: int,
    loja_id: int | None = None
):

    db: Session = SessionLocal()

    resultados = []

    try:

        # ----------------------------------------------------
        # FUNCIONÁRIO
        # ----------------------------------------------------

        funcionario = (
            db.query(Funcionario)
            .filter(
                Funcionario.id == funcionario_id
            )
            .first()
        )

        if not funcionario:

            raise HTTPException(
                status_code=404,
                detail="Funcionário não encontrado."
            )

        # ----------------------------------------------------
        # LOJAS ASSOCIADAS
        # ----------------------------------------------------

        relacionamentos_query = db.query(FuncionarioLoja).filter(
            FuncionarioLoja.funcionario_id == funcionario.id
        )
        if loja_id is not None:
            relacionamentos_query = relacionamentos_query.filter(
                FuncionarioLoja.loja_id == loja_id
            )
        relacionamentos = relacionamentos_query.all()

        if not relacionamentos:
            mensagem = "Funcionário não possui nenhuma empresa associada."
            url = "/funcionarios"
            if loja_id is not None:
                url += f"?loja_id={loja_id}&"
            else:
                url += "?"

            return RedirectResponse(
                url=url + "erro=" + quote_plus(mensagem),
                status_code=303
            )

        # ----------------------------------------------------
        # CADA RELÓGIO
        # ----------------------------------------------------

        for relacionamento in relacionamentos:

            loja = (
                db.query(Loja)
                .filter(
                    Loja.id == relacionamento.loja_id
                )
                .first()
            )

            if not loja:
                continue

            perfil = criar_perfil_funcionario(
                funcionario,
                relacionamento
            )
            equipamento = None

            try:

                # =================================================
                # DEFINIR MODO DO RELÓGIO
                # =================================================

                layout = (
                    loja.afd_layout or "legado"
                ).lower().strip()

                if layout in ("671", "portaria671"):

                    mode = 671

                    if not perfil.cpf:

                        raise Exception(
                            "Funcionário não possui CPF "
                            "para o modo Portaria 671."
                        )

                else:

                    mode = 0

                    if not perfil.pis:

                        raise Exception(
                            "Funcionário não possui PIS "
                            "para o modo Legado."
                        )

                # =================================================
                # CONECTAR
                # =================================================

                equipamento = IDClass(
                    loja.ip,
                    username=loja.usuario or "admin",
                    password=loja.senha or "7070",
                    timeout=30
                )

                equipamento.login_device()

                # =================================================
                # CADASTRAR
                # =================================================

                resposta = equipamento.cadastrar_usuario(
                    nome=perfil.nome,
                    matricula=perfil.matricula,
                    cpf=perfil.cpf,
                    pis=perfil.pis,
                    admin=perfil.administrador,
                    templates=(
                        json.loads(perfil.biometrias)
                        if perfil.biometrias
                        else None
                    ),
                    mode=mode
                )

                resultados.append({
                    "loja_id": loja.id,
                    "loja": loja.numero,
                    "nome": loja.nome,
                    "layout": layout,
                    "mode": mode,
                    "success": True,
                    "mensagem":
                        "Funcionário cadastrado com sucesso.",
                    "resposta": resposta
                })

            except Exception as e:

                resultados.append({
                    "loja_id": loja.id,
                    "loja": loja.numero,
                    "nome": loja.nome,
                    "layout":
                        loja.afd_layout or "legado",
                    "success": False,
                    "mensagem": str(e)
                })

            finally:

                if equipamento:

                    try:
                        equipamento.logout()
                    except Exception:
                        pass

        return {
            "success": all(
                resultado["success"]
                for resultado in resultados
            ),
            "funcionario_id": funcionario.id,
            "matricula": (
                criar_perfil_funcionario(
                    funcionario,
                    relacionamentos[0]
                ).matricula
                if relacionamentos
                else funcionario.matricula
            ),
            "nome": (
                criar_perfil_funcionario(
                    funcionario,
                    relacionamentos[0]
                ).nome
                if relacionamentos
                else funcionario.nome
            ),
            "resultados": resultados
        }

    finally:

        db.close()
    
# ============================================================
# ATUALIZAR FUNCIONÁRIO NOS RELÓGIOS
# ============================================================

@router.post(
    "/funcionarios/{funcionario_id}/atualizar-relogios"
)
async def atualizar_funcionario_relogios(
    funcionario_id: int,
    loja_id: int | None = None
):

    db: Session = SessionLocal()

    resultados = []

    try:

        # ----------------------------------------------------
        # FUNCIONÁRIO
        # ----------------------------------------------------

        funcionario = (
            db.query(Funcionario)
            .filter(
                Funcionario.id == funcionario_id
            )
            .first()
        )

        if not funcionario:

            raise HTTPException(
                status_code=404,
                detail="Funcionário não encontrado."
            )

        # ----------------------------------------------------
        # LOJAS ASSOCIADAS
        # ----------------------------------------------------

        relacionamentos_query = db.query(FuncionarioLoja).filter(
            FuncionarioLoja.funcionario_id == funcionario.id
        )
        if loja_id is not None:
            relacionamentos_query = relacionamentos_query.filter(
                FuncionarioLoja.loja_id == loja_id
            )
        relacionamentos = relacionamentos_query.all()

        if not relacionamentos:

            raise HTTPException(
                status_code=400,
                detail=(
                    "Funcionário não possui "
                    "nenhuma loja associada."
                )
            )

        # ----------------------------------------------------
        # ATUALIZAR CADA RELÓGIO
        # ----------------------------------------------------

        for relacionamento in relacionamentos:

            loja = (
                db.query(Loja)
                .filter(
                    Loja.id == relacionamento.loja_id
                )
                .first()
            )

            if not loja:
                continue

            perfil = criar_perfil_funcionario(
                funcionario,
                relacionamento
            )
            equipamento = None

            try:

                layout = (
                    loja.afd_layout or "legado"
                ).lower().strip()

                # ------------------------------------------------
                # DEFINIR MODO
                # ------------------------------------------------

                if layout in ("671", "portaria671"):

                    mode = 671

                    if not perfil.cpf:

                        raise Exception(
                            "Funcionário não possui CPF "
                            "para o modo Portaria 671."
                        )

                    identificador_chave = "cpf"

                else:

                    mode = 0

                    if not perfil.pis:

                        raise Exception(
                            "Funcionário não possui PIS "
                            "para o modo Legado."
                        )

                    identificador_chave = "pis"

                # ------------------------------------------------
                # CONECTAR
                # ------------------------------------------------

                equipamento = IDClass(
                    loja.ip,
                    username=loja.usuario or "admin",
                    password=loja.senha or "7070",
                    timeout=30
                )

                equipamento.login_device()

                usuario_existente = equipamento.get_user_by_registration(
                    perfil.matricula,
                    mode=mode
                )

                if usuario_existente:
                    identificador_relogio = usuario_existente.get(
                        identificador_chave
                    )
                    if identificador_relogio is not None:
                        if identificador_chave == "cpf":
                            funcionario.cpf = _normalizar_cpf_relogio(
                                identificador_relogio
                            )
                            perfil.cpf = funcionario.cpf
                        else:
                            funcionario.pis = str(identificador_relogio)
                            perfil.pis = funcionario.pis

                    for atributo, chave in (
                        ("codigo", "code"),
                        ("rfid", "rfid"),
                        ("bars", "bars"),
                    ):
                        valor = usuario_existente.get(chave)
                        if (
                            valor is not None
                            and str(valor).strip()
                            and _identificador_disponivel(
                                perfil,
                                atributo,
                                valor,
                                loja.id
                            )
                        ):
                            setattr(perfil, atributo, valor)

                _garantir_identificadores(perfil, loja.id)

                # ------------------------------------------------
                # ATUALIZAR
                # ------------------------------------------------

                resposta = equipamento.sincronizar_usuario(
                    nome=perfil.nome,
                    matricula=perfil.matricula,
                    cpf=perfil.cpf,
                    pis=perfil.pis,
                    codigo=perfil.codigo,
                    rfid=perfil.rfid,
                    bars=perfil.bars,
                    admin=perfil.administrador,
                    mode=mode
                )
                salvar_perfil_empresa(relacionamento, perfil)

                resultados.append({
                    "loja_id": loja.id,
                    "loja": loja.numero,
                    "nome": loja.nome,
                    "layout": layout,
                    "mode": mode,
                    "success": True,
                    "mensagem":
                        "Funcionário atualizado com sucesso.",
                    "resposta": resposta
                })

            except Exception as e:

                resultados.append({
                    "loja_id": loja.id,
                    "loja": loja.numero,
                    "nome": loja.nome,
                    "layout":
                        loja.afd_layout or "legado",
                    "success": False,
                    "mensagem": str(e)
                })

            finally:

                if equipamento:

                    try:
                        equipamento.logout()
                    except Exception:
                        pass

        sucesso = all(
            resultado["success"]
            for resultado in resultados
        )
        db.commit()

        detalhes = " | ".join(
            f"Empresa {resultado['loja']:02d}: {resultado['mensagem']}"
            for resultado in resultados
            if not resultado["success"]
        )

        mensagem = (
            "Funcionário atualizado nos relógios."
            if sucesso
            else (
                "Falha ao atualizar o funcionário em uma ou mais empresas. "
                + detalhes
            )
        )

        url = "/funcionarios"
        if loja_id is not None:
            url += f"?loja_id={loja_id}"

        return RedirectResponse(
            url=url + ("&" if "?" in url else "?")
            + ("sucesso=" if sucesso else "erro=")
            + quote_plus(mensagem),
            status_code=303
        )

    except HTTPException as erro:
        mensagem = str(erro.detail)
        url = "/funcionarios"
        if loja_id is not None:
            url += f"?loja_id={loja_id}&"
        else:
            url += "?"

        return RedirectResponse(
            url=url + "erro=" + quote_plus(mensagem),
            status_code=303
        )

    finally:

        db.close()
