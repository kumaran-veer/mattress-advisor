"""Manually approve a manufacturer model ↔ BigCommerce parent product association.

Example: python -m manufacturer_rag.verify_mapping --model-key KINGSDOWN:SILENT_PARTNER_XTECH:X1F --product-id 123 --reviewer human
"""
import argparse
import os


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--model-key',required=True)
    p.add_argument('--product-id',type=int,required=True)
    p.add_argument('--reviewer',required=True)
    p.add_argument('--note',default='')
    a=p.parse_args()
    if a.product_id<=0 or not a.reviewer.strip(): p.error('Positive parent product ID and reviewer required')
    import psycopg
    with psycopg.connect(os.environ['DATABASE_URL']) as conn:
        with conn.cursor() as cur:
            cur.execute('''INSERT INTO manufacturer_product_mappings(model_key,bigcommerce_product_id,verified_by,note)
                VALUES (%s,%s,%s,%s) ON CONFLICT(model_key) DO UPDATE SET
                bigcommerce_product_id=EXCLUDED.bigcommerce_product_id, verified_at=now(),
                verified_by=EXCLUDED.verified_by,note=EXCLUDED.note''',
                (a.model_key,a.product_id,a.reviewer,a.note))
        conn.commit()
    print('Verified mapping saved')
if __name__=='__main__': main()
