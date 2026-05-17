from sqlalchemy import Column, Integer, String, Boolean, DateTime, Float, Text, ForeignKey
from sqlalchemy.orm import relationship
from sqlalchemy.types import JSON
from datetime import datetime
from app.database import Base


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    nombre_completo = Column(String, nullable=False)
    role = Column(String, default="aspirante")
    created_at = Column(DateTime, default=datetime.utcnow)
    aplicaciones = relationship("Aplicacion", back_populates="user")


class Convocatoria(Base):
    __tablename__ = "convocatorias"
    id = Column(Integer, primary_key=True, index=True)
    titulo = Column(String, nullable=False)
    descripcion = Column(Text)
    num_plazas = Column(Integer, default=1)
    departamento = Column(String)
    requisitos = Column(JSON, default=list)
    puntaje_minimo = Column(Float, default=60.0)
    fecha_apertura = Column(DateTime)
    fecha_cierre = Column(DateTime)
    activa = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    aplicaciones = relationship("Aplicacion", back_populates="convocatoria")


class Aplicacion(Base):
    __tablename__ = "aplicaciones"
    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    convocatoria_id = Column(Integer, ForeignKey("convocatorias.id"), nullable=False)
    cv_filename = Column(String)
    cv_path = Column(String)
    datos_extraidos = Column(JSON)
    puntaje = Column(Float)
    observaciones = Column(Text)
    estado = Column(String, default="pendiente")
    created_at = Column(DateTime, default=datetime.utcnow)
    user = relationship("User", back_populates="aplicaciones")
    convocatoria = relationship("Convocatoria", back_populates="aplicaciones")
