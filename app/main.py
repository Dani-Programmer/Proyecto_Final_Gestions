from fastapi import FastAPI, Request, Depends, HTTPException, Form, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from sqlalchemy.orm import Session
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv
import json, os

load_dotenv()

from app.database import engine, get_db, Base
from app.models import User, Convocatoria, Aplicacion
from app.auth import hash_password, verify_password, create_access_token, get_user_from_request
from app.cv_processor import extract_text, analyze_cv_with_ai, evaluar_aplicacion

Base.metadata.create_all(bind=engine)

app = FastAPI(title="Sistema de Aspirantes Docentes — Universidad de Caldas")

BASE_DIR = Path(__file__).parent
UPLOAD_DIR = BASE_DIR.parent / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)

app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def tr(request: Request, name: str, ctx: dict) -> HTMLResponse:
    """Wrapper for Starlette 1.0 TemplateResponse(request, name, context) API."""
    return templates.TemplateResponse(request, name, ctx)


# ─────────────────────────────────────────────────
# Startup: crear admin por defecto
# ─────────────────────────────────────────────────

@app.on_event("startup")
def create_default_admin():
    from app.database import SessionLocal
    db = SessionLocal()
    try:
        if not db.query(User).filter(User.role == "admin").first():
            db.add(User(
                email="admin@ucaldas.edu.co",
                password_hash=hash_password("Admin2024*"),
                nombre_completo="Administrador Sistema",
                role="admin"
            ))
            db.commit()
    finally:
        db.close()


# ─────────────────────────────────────────────────
# Auth routes
# ─────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    user = get_user_from_request(request)
    if not user:
        return RedirectResponse("/login")
    return RedirectResponse("/admin/" if user.get("role") == "admin" else "/aspirante/")


@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, success: str = None):
    user = get_user_from_request(request)
    if user:
        return RedirectResponse("/")
    return tr(request, "login.html", {"success": success})


@app.post("/login", response_class=HTMLResponse)
async def login_post(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db)
):
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(password, user.password_hash):
        return tr(request, "login.html", {"error": "Correo o contraseña incorrectos."})
    token = create_access_token({
        "sub": str(user.id),
        "email": user.email,
        "role": user.role,
        "nombre": user.nombre_completo
    })
    redirect = "/admin/" if user.role == "admin" else "/aspirante/"
    resp = RedirectResponse(redirect, status_code=302)
    resp.set_cookie("access_token", token, httponly=True, max_age=28800)
    return resp


@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request):
    return tr(request, "register.html", {})


@app.post("/register", response_class=HTMLResponse)
async def register_post(
    request: Request,
    nombre_completo: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    confirm_password: str = Form(...),
    db: Session = Depends(get_db)
):
    if password != confirm_password:
        return tr(request, "register.html", {"error": "Las contraseñas no coinciden."})
    if db.query(User).filter(User.email == email).first():
        return tr(request, "register.html", {"error": "Este correo ya está registrado."})
    db.add(User(
        email=email,
        password_hash=hash_password(password),
        nombre_completo=nombre_completo,
        role="aspirante"
    ))
    db.commit()
    return RedirectResponse("/login?success=1", status_code=302)


@app.get("/logout")
async def logout():
    resp = RedirectResponse("/login", status_code=302)
    resp.delete_cookie("access_token")
    return resp


# ─────────────────────────────────────────────────
# Admin routes
# ─────────────────────────────────────────────────

@app.get("/admin/", response_class=HTMLResponse)
async def admin_dashboard(request: Request, db: Session = Depends(get_db)):
    user = get_user_from_request(request)
    if not user or user.get("role") != "admin":
        return RedirectResponse("/login")

    stats = {
        "aspirantes": db.query(User).filter(User.role == "aspirante").count(),
        "convocatorias": db.query(Convocatoria).count(),
        "aplicaciones": db.query(Aplicacion).count(),
        "aprobados": db.query(Aplicacion).filter(Aplicacion.estado == "aprobado").count(),
    }
    convocatorias = db.query(Convocatoria).order_by(Convocatoria.created_at.desc()).limit(5).all()
    recientes = db.query(Aplicacion).order_by(Aplicacion.created_at.desc()).limit(8).all()
    return tr(request, "admin/dashboard.html", {
        "user": user, "stats": stats,
        "convocatorias": convocatorias, "recientes": recientes
    })


@app.get("/admin/convocatorias", response_class=HTMLResponse)
async def admin_list_convocatorias(request: Request, db: Session = Depends(get_db)):
    user = get_user_from_request(request)
    if not user or user.get("role") != "admin":
        return RedirectResponse("/login")
    convocatorias = db.query(Convocatoria).order_by(Convocatoria.created_at.desc()).all()
    return tr(request, "admin/convocatorias.html", {"user": user, "convocatorias": convocatorias})


@app.get("/admin/convocatorias/nueva", response_class=HTMLResponse)
async def admin_nueva_conv_page(request: Request):
    user = get_user_from_request(request)
    if not user or user.get("role") != "admin":
        return RedirectResponse("/login")
    return tr(request, "admin/nueva_convocatoria.html", {"user": user})


@app.post("/admin/convocatorias/nueva")
async def admin_crear_conv(
    request: Request,
    titulo: str = Form(...),
    descripcion: str = Form(""),
    num_plazas: int = Form(1),
    departamento: str = Form(""),
    puntaje_minimo: float = Form(60.0),
    fecha_cierre: str = Form(...),
    requisitos_json: str = Form("[]"),
    db: Session = Depends(get_db)
):
    user = get_user_from_request(request)
    if not user or user.get("role") != "admin":
        return RedirectResponse("/login")
    try:
        requisitos = json.loads(requisitos_json)
    except Exception:
        requisitos = []

    conv = Convocatoria(
        titulo=titulo, descripcion=descripcion, num_plazas=num_plazas,
        departamento=departamento, puntaje_minimo=puntaje_minimo,
        fecha_apertura=datetime.utcnow(),
        fecha_cierre=datetime.strptime(fecha_cierre, "%Y-%m-%d"),
        requisitos=requisitos, activa=True
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return RedirectResponse(f"/admin/convocatorias/{conv.id}", status_code=302)


@app.get("/admin/convocatorias/{conv_id}", response_class=HTMLResponse)
async def admin_ver_conv(request: Request, conv_id: int, db: Session = Depends(get_db)):
    user = get_user_from_request(request)
    if not user or user.get("role") != "admin":
        return RedirectResponse("/login")
    conv = db.query(Convocatoria).filter(Convocatoria.id == conv_id).first()
    if not conv:
        raise HTTPException(404, "Convocatoria no encontrada")
    aplicaciones = (
        db.query(Aplicacion)
        .filter(Aplicacion.convocatoria_id == conv_id)
        .order_by(Aplicacion.puntaje.desc())
        .all()
    )
    return tr(request, "admin/detalle_convocatoria.html", {
        "user": user, "convocatoria": conv, "aplicaciones": aplicaciones
    })


@app.post("/admin/convocatorias/{conv_id}/toggle")
async def admin_toggle_conv(conv_id: int, db: Session = Depends(get_db)):
    conv = db.query(Convocatoria).filter(Convocatoria.id == conv_id).first()
    if conv:
        conv.activa = not conv.activa
        db.commit()
    return RedirectResponse(f"/admin/convocatorias/{conv_id}", status_code=302)


@app.get("/admin/aspirante/{app_id}", response_class=HTMLResponse)
async def admin_ver_aspirante(request: Request, app_id: int, db: Session = Depends(get_db)):
    user = get_user_from_request(request)
    if not user or user.get("role") != "admin":
        return RedirectResponse("/login")
    aplicacion = db.query(Aplicacion).filter(Aplicacion.id == app_id).first()
    if not aplicacion:
        raise HTTPException(404, "Aplicación no encontrada")
    return tr(request, "admin/detalle_aspirante.html", {"user": user, "aplicacion": aplicacion})


@app.post("/admin/aspirante/{app_id}/estado")
async def admin_cambiar_estado(
    app_id: int, estado: str = Form(...), db: Session = Depends(get_db)
):
    aplicacion = db.query(Aplicacion).filter(Aplicacion.id == app_id).first()
    if not aplicacion:
        raise HTTPException(404)
    aplicacion.estado = estado
    db.commit()
    return RedirectResponse(f"/admin/aspirante/{app_id}", status_code=302)


@app.post("/admin/aspirante/{app_id}/evaluar")
async def admin_evaluar(app_id: int, db: Session = Depends(get_db)):
    aplicacion = db.query(Aplicacion).filter(Aplicacion.id == app_id).first()
    if not aplicacion or not aplicacion.datos_extraidos:
        raise HTTPException(400, "No hay datos para evaluar")
    puntaje, obs = evaluar_aplicacion(
        aplicacion.datos_extraidos, aplicacion.convocatoria.requisitos or []
    )
    aplicacion.puntaje = puntaje
    aplicacion.observaciones = obs
    aplicacion.estado = "aprobado" if puntaje >= aplicacion.convocatoria.puntaje_minimo else "en_revision"
    db.commit()
    return RedirectResponse(f"/admin/aspirante/{app_id}", status_code=302)


# ─────────────────────────────────────────────────
# Aspirante routes
# ─────────────────────────────────────────────────

@app.get("/aspirante/", response_class=HTMLResponse)
async def aspirante_dashboard(request: Request, db: Session = Depends(get_db)):
    user = get_user_from_request(request)
    if not user:
        return RedirectResponse("/login")
    if user.get("role") == "admin":
        return RedirectResponse("/admin/")
    mis_aplicaciones = (
        db.query(Aplicacion)
        .filter(Aplicacion.user_id == int(user["sub"]))
        .order_by(Aplicacion.created_at.desc())
        .all()
    )
    aplicadas_ids = {a.convocatoria_id for a in mis_aplicaciones}
    convocatorias = db.query(Convocatoria).filter(Convocatoria.activa == True).all()
    return tr(request, "aspirante/dashboard.html", {
        "user": user, "mis_aplicaciones": mis_aplicaciones,
        "convocatorias": convocatorias, "aplicadas_ids": aplicadas_ids
    })


@app.get("/aspirante/aplicar/{conv_id}", response_class=HTMLResponse)
async def aspirante_aplicar_page(request: Request, conv_id: int, db: Session = Depends(get_db)):
    user = get_user_from_request(request)
    if not user:
        return RedirectResponse("/login")
    conv = db.query(Convocatoria).filter(
        Convocatoria.id == conv_id, Convocatoria.activa == True
    ).first()
    if not conv:
        raise HTTPException(404)
    existing = db.query(Aplicacion).filter(
        Aplicacion.user_id == int(user["sub"]), Aplicacion.convocatoria_id == conv_id
    ).first()
    if existing:
        return RedirectResponse(f"/aspirante/resultado/{existing.id}")
    return tr(request, "aspirante/aplicar.html", {"user": user, "convocatoria": conv})


@app.post("/aspirante/aplicar/{conv_id}")
async def aspirante_enviar(
    request: Request, conv_id: int,
    cv_file: UploadFile = File(...), db: Session = Depends(get_db)
):
    user = get_user_from_request(request)
    if not user:
        return RedirectResponse("/login")
    existing = db.query(Aplicacion).filter(
        Aplicacion.user_id == int(user["sub"]), Aplicacion.convocatoria_id == conv_id
    ).first()
    if existing:
        return RedirectResponse(f"/aspirante/resultado/{existing.id}", status_code=302)

    filename = cv_file.filename
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ("pdf", "docx"):
        conv = db.query(Convocatoria).filter(Convocatoria.id == conv_id).first()
        return tr(request, "aspirante/aplicar.html", {
            "user": user, "convocatoria": conv,
            "error": "Solo se aceptan archivos PDF o DOCX."
        })

    save_path = UPLOAD_DIR / f"cv_{user['sub']}_{conv_id}_{filename}"
    content = await cv_file.read()
    with open(save_path, "wb") as f:
        f.write(content)

    try:
        cv_text = extract_text(str(save_path), filename)
        datos_cv = analyze_cv_with_ai(cv_text)
    except Exception as e:
        datos_cv = {"error": str(e), "resumen_perfil": "No se pudo procesar automáticamente."}

    conv = db.query(Convocatoria).filter(Convocatoria.id == conv_id).first()
    puntaje, obs = evaluar_aplicacion(datos_cv, conv.requisitos or [])
    estado = ("aprobado" if puntaje >= conv.puntaje_minimo else "en_revision") if conv.requisitos else "pendiente"

    aplicacion = Aplicacion(
        user_id=int(user["sub"]), convocatoria_id=conv_id,
        cv_filename=filename, cv_path=str(save_path),
        datos_extraidos=datos_cv,
        puntaje=puntaje if conv.requisitos else None,
        observaciones=obs if conv.requisitos else None,
        estado=estado
    )
    db.add(aplicacion)
    db.commit()
    db.refresh(aplicacion)
    return RedirectResponse(f"/aspirante/resultado/{aplicacion.id}", status_code=302)


@app.get("/aspirante/resultado/{app_id}", response_class=HTMLResponse)
async def aspirante_resultado(request: Request, app_id: int, db: Session = Depends(get_db)):
    user = get_user_from_request(request)
    if not user:
        return RedirectResponse("/login")
    aplicacion = db.query(Aplicacion).filter(Aplicacion.id == app_id).first()
    if not aplicacion:
        raise HTTPException(404)
    if user.get("role") != "admin" and aplicacion.user_id != int(user["sub"]):
        raise HTTPException(403)
    return tr(request, "aspirante/resultado.html", {"user": user, "aplicacion": aplicacion})


# ─────────────────────────────────────────────────
# API para procesamiento AJAX de CV
# ─────────────────────────────────────────────────

@app.post("/api/procesar-cv")
async def api_procesar_cv(cv_file: UploadFile = File(...)):
    filename = cv_file.filename
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ("pdf", "docx"):
        raise HTTPException(400, "Formato no soportado. Use PDF o DOCX.")
    tmp_path = UPLOAD_DIR / f"tmp_{filename}"
    content = await cv_file.read()
    with open(tmp_path, "wb") as f:
        f.write(content)
    try:
        cv_text = extract_text(str(tmp_path), filename)
        datos = analyze_cv_with_ai(cv_text)
    finally:
        try:
            os.remove(tmp_path)
        except Exception:
            pass
    return JSONResponse(datos)
