# -*- coding: utf-8 -*-
"""Интерфейс для записей результатов обработки ПД в PostgreSQL."""


class DocumentStorer:
    def __init__(self, db_config):
        self.db_config = db_config
    
    def connect(self):
        import psycopg2
        return psycopg2.connect(**self.db_config)
    
    def ensure_project(self, project_code, project_name, oks_type='nonlinear', access_level='internal'):
        conn = self.connect()
        cur = conn.cursor()
        try:
            cur.execute("""
                INSERT INTO public.projects
                    (owner_org, code, name, oks_type, lifecycle_phase, access_level)
                VALUES ('imported', %s, %s, %s, 'design', %s)
                ON CONFLICT (code) DO UPDATE SET name = EXCLUDED.name, updated_at = now()
                RETURNING id
            """, (project_code, project_name[:256], oks_type, access_level))
            pid = cur.fetchone()[0]
            conn.commit()
            return pid
        finally:
            cur.close()
            conn.close()
    
    def ensure_building(self, project_id, name, kind='building', code=None):
        conn = self.connect()
        cur = conn.cursor()
        try:
            if code is not None:
                cur.execute("""
                    INSERT INTO public.buildings (project_id, name, kind, code)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (project_id, code) DO UPDATE
                      SET name = EXCLUDED.name, updated_at = now()
                    RETURNING id
                """, (project_id, name[:256], kind, code))
                bid = cur.fetchone()[0]
            else:
                cur.execute(
                    "select id from public.buildings where project_id=%s and name=%s limit 1",
                    (project_id, name[:256]))
                row = cur.fetchone()
                if row:
                    bid = row[0]
                else:
                    cur.execute(
                        "INSERT INTO public.buildings (project_id, name, kind) "
                        "VALUES (%s, %s, %s) RETURNING id",
                        (project_id, name[:256], kind))
                    bid = cur.fetchone()[0]
            conn.commit()
            return bid
        finally:
            cur.close()
            conn.close()
    
    def ensure_document(self, project_id, building_id, stage_id, code, title, doc_type, section_code=None):
        conn = self.connect()
        cur = conn.cursor()
        try:
            cur.execute("""
                INSERT INTO public.documents 
                    (project_id, building_id, stage_id, code, title, doc_type, section_code)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (project_id, code) DO UPDATE SET
                    title = EXCLUDED.title, doc_type = EXCLUDED.doc_type, updated_at = now()
                RETURNING id
            """, (project_id, building_id, stage_id, code[:100], title[:500], doc_type, section_code))
            did = cur.fetchone()[0]
            conn.commit()
            return did
        finally:
            cur.close()
            conn.close()
    
    def insert_document_version(self, document_id, project_id, building_id, stage_id, file_path, source_kind):
        conn = self.connect()
        cur = conn.cursor()
        try:
            cur.execute("""
                INSERT INTO public.document_versions 
                    (document_id, project_id, building_id, stage_id, status, file_path, source_kind)
                VALUES (%s, %s, %s, %s, 'approved', %s, %s)
                RETURNING id, version_number
            """, (document_id, project_id, building_id, stage_id, file_path[:500], source_kind))
            ver_id, ver_num = cur.fetchone()
            conn.commit()
            return {'version_id': ver_id, 'version_number': ver_num}
        finally:
            cur.close()
            conn.close()
