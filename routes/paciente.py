from flask import Blueprint, render_template, request, redirect, url_for, flash, session, send_file, jsonify
from auth import paciente_required
from database import get_db_connection
from agendamento_utils import obter_confirmacoes_pendentes, confirmar_consulta, obter_agendamentos_futuros
import logging
import os

paciente_bp = Blueprint('paciente', __name__)

@paciente_bp.route('/dashboard')
@paciente_required
def dashboard():
    """Patient dashboard"""
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            paciente_id = session.get('user_id')
            
            # Get patient info
            cursor.execute('''
                SELECT p.*, m.nome as medico_nome
                FROM pacientes p
                LEFT JOIN medicos m ON p.medico_id = m.id
                WHERE p.id = ?
            ''', (paciente_id,))
            paciente = cursor.fetchone()
            
            # Get sessions
            cursor.execute('''
                SELECT * FROM sessoes
                WHERE paciente_id = ?
                ORDER BY numero_sessao
            ''', (paciente_id,))
            sessoes = cursor.fetchall()
            
            # Get reports
            cursor.execute('''
                SELECT * FROM laudos
                WHERE paciente_id = ?
                ORDER BY data_upload DESC
            ''', (paciente_id,))
            laudos = cursor.fetchall()
            
            # Get patient senhas/passwords
            cursor.execute('''
                SELECT * FROM senhas 
                WHERE paciente_id = ? AND ativo = 1
                ORDER BY 
                    CASE 
                        WHEN tipo = 'teste_neuropsicologico' THEN 1 
                        WHEN tipo = 'consulta_sessao' THEN 2 
                        ELSE 3 
                    END, data_criacao DESC
            ''', (paciente_id,))
            senhas = cursor.fetchall()
            
            # Get pending confirmations using utility function
            confirmacoes_pendentes = obter_confirmacoes_pendentes(paciente_id)
            
            # Get all future appointments for this patient
            agendamentos_futuros = obter_agendamentos_futuros(paciente_id=paciente_id)
            
            return render_template('paciente/dashboard.html',
                                 paciente=paciente,
                                 sessoes=sessoes,
                                 laudos=laudos,
                                 senhas=senhas,
                                 confirmacoes_pendentes=confirmacoes_pendentes,
                                 agendamentos_futuros=agendamentos_futuros)
    
    except Exception as e:
        logging.error(f"Paciente dashboard error: {e}")
        flash('Erro ao carregar informações', 'error')
        return render_template('paciente/dashboard.html',
                             paciente={},
                             sessoes=[],
                             laudos=[],
                             senhas=[])

@paciente_bp.route('/download_laudo/<int:laudo_id>')
@paciente_required
def download_laudo(laudo_id):
    """Download patient report"""
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            paciente_id = session.get('user_id')
            
            # Verify report belongs to patient
            cursor.execute('''
                SELECT arquivo FROM laudos
                WHERE id = ? AND paciente_id = ?
            ''', (laudo_id, paciente_id))
            
            result = cursor.fetchone()
            if result:
                file_path = os.path.join('uploads', result['arquivo'])
                if os.path.exists(file_path):
                    return send_file(file_path, as_attachment=True)
                else:
                    flash('Arquivo não encontrado', 'error')
            else:
                flash('Acesso negado', 'error')
    
    except Exception as e:
        logging.error(f"Download laudo error: {e}")
        flash('Erro ao baixar arquivo', 'error')
    
    return redirect(url_for('paciente.dashboard'))

@paciente_bp.route('/perfil')
@paciente_required
def perfil_completo():
    """Enhanced patient profile with permanent access features"""
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            paciente_id = session.get('user_id')
            
            # Get comprehensive patient info
            cursor.execute('''
                SELECT p.*, m.nome as medico_nome
                FROM pacientes p
                LEFT JOIN medicos m ON p.medico_id = m.id
                WHERE p.id = ?
            ''', (paciente_id,))
            paciente = cursor.fetchone()
            
            # Get all sessions with detailed info
            cursor.execute('''
                SELECT * FROM sessoes
                WHERE paciente_id = ?
                ORDER BY numero_sessao DESC
            ''', (paciente_id,))
            sessoes = cursor.fetchall()
            
            # Get all reports/laudos
            cursor.execute('''
                SELECT * FROM laudos
                WHERE paciente_id = ?
                ORDER BY data_upload DESC
            ''', (paciente_id,))
            laudos = cursor.fetchall()
            
            # Get patient senhas/passwords
            cursor.execute('''
                SELECT * FROM senhas 
                WHERE paciente_id = ? AND ativo = 1
                ORDER BY 
                    CASE 
                        WHEN tipo = 'teste_neuropsicologico' THEN 1 
                        WHEN tipo = 'consulta_sessao' THEN 2 
                        ELSE 3 
                    END, data_criacao DESC
            ''', (paciente_id,))
            senhas = cursor.fetchall()
            
            # Get pending confirmations
            cursor.execute('''
                SELECT c.*, a.data_agendamento, a.observacoes, 
                       m.nome as medico_nome
                FROM confirmacoes_consulta c
                JOIN agendamentos a ON c.agendamento_id = a.id
                JOIN medicos m ON a.medico_id = m.id
                WHERE c.paciente_id = ? AND c.confirmado IS NULL AND a.ativo = 1
                ORDER BY a.data_agendamento ASC
            ''', (paciente_id,))
            confirmacoes_pendentes = cursor.fetchall()
            
            return render_template('paciente/perfil_completo.html',
                                 paciente=paciente,
                                 sessoes=sessoes,
                                 laudos=laudos,
                                 senhas=senhas,
                                 confirmacoes_pendentes=confirmacoes_pendentes)
    
    except Exception as e:
        logging.error(f"Patient profile error: {e}")
        flash('Erro ao carregar perfil completo', 'error')
        return redirect(url_for('paciente.dashboard'))

@paciente_bp.route('/confirmar_consulta/<int:confirmacao_id>', methods=['POST'])
@paciente_required
def confirmar_consulta_route(confirmacao_id):
    """Confirm or reject appointment"""
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            paciente_id = session.get('user_id')
            
            # Verify confirmation belongs to patient
            cursor.execute('''
                SELECT c.*, a.medico_id, a.data_agendamento
                FROM confirmacoes_consulta c
                JOIN agendamentos a ON c.agendamento_id = a.id
                WHERE c.id = ? AND c.paciente_id = ? AND c.confirmado IS NULL
            ''', (confirmacao_id, paciente_id))
            confirmacao = cursor.fetchone()
            
            if not confirmacao:
                flash('Confirmação não encontrada ou já processada', 'error')
                return redirect(url_for('paciente.dashboard'))
            
            confirmado = request.form.get('confirmado')  # '1' for confirmed, '0' for rejected
            observacoes = request.form.get('observacoes', '')
            
            if confirmado not in ['0', '1']:
                flash('Resposta inválida', 'error')
                return redirect(url_for('paciente.dashboard'))
            
            # Update confirmation
            cursor.execute('''
                UPDATE confirmacoes_consulta 
                SET confirmado = ?, data_confirmacao = datetime('now'),
                    observacoes_paciente = ?
                WHERE id = ?
            ''', (int(confirmado), observacoes, confirmacao_id))
            
            # Get doctor info for notification
            cursor.execute('''
                SELECT m.nome as medico_nome, m.tipo, m.equipe_id
                FROM medicos m
                WHERE m.id = ?
            ''', (confirmacao['medico_id'],))
            medico = cursor.fetchone()
            
            conn.commit()
            
            if confirmado == '1':
                flash('Consulta confirmada com sucesso!', 'success')
            else:
                flash('Consulta cancelada. O médico será notificado.', 'info')
    
    except Exception as e:
        logging.error(f"Confirmar consulta error: {e}")
        flash('Erro ao processar confirmação', 'error')
    
    return redirect(url_for('paciente.dashboard'))