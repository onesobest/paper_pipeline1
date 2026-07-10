import sqlite3
import sys
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / 'data' / 'paper_pipeline.sqlite3'

def main(job_id=None):
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    print('DB:', DB)
    print('Jobs:')
    for row in conn.execute('SELECT id,status,message,total,completed,success,failed,broken FROM jobs'):
        print(dict(row))
    if job_id:
        print('\nItems for job', job_id)
        rows = conn.execute('SELECT id,doi,status,pdf_path,error FROM paper_items WHERE job_id=?', (job_id,)).fetchall()
        print('count', len(rows))
        for r in rows[:200]:
            print(dict(r))
        print('\nRecent attempts:')
        for r in conn.execute('SELECT id,item_id,channel,attempt_no,status,error,started_at,finished_at FROM channel_attempts WHERE job_id=? ORDER BY id DESC LIMIT 200', (job_id,)).fetchall():
            print(dict(r))
    conn.close()

if __name__ == '__main__':
    if len(sys.argv) > 1:
        main(sys.argv[1])
    else:
        main()
