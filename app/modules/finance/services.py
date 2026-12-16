from datetime import datetime

def post_journal(cursor, ref_module, ref_doc, description, debit_account, credit_account, amount):
    journal_no = f"JRN-{datetime.now().strftime('%Y%m%d%H%M%S%f')[:17]}"
    cursor.execute("""
        INSERT INTO journal_entries
        (journal_no, ref_module, ref_doc, description, debit_account, credit_account, amount)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
    """, (journal_no, ref_module, ref_doc, description, debit_account, credit_account, amount))
    return cursor.lastrowid
