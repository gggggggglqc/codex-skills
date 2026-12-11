SELECT c.id config_id,c.config_name,c.handle_type,c.asset_category_ids,c.asset_belong_pojo,c.update_time config_updated,d.id detail_config_id,d.subject_code,d.amount_direction,d.charge_against,d.amount_field,s.subject_full_name,s.is_last_level FROM fms_support.asset_voucher_config c LEFT JOIN fms_support.asset_voucher_config_detail d ON c.id=d.config_id LEFT JOIN fms_support.subject s ON s.account_set=c.account_set AND s.subject_code=d.subject_code WHERE c.account_set=%(account_set)s ORDER BY c.id,d.id;

SELECT id,card_id,detail_flow_id,account_set,push_status,handle_type,billing_date,org_code,asset_card_code,asset_code,asset_name,asset_category_id,asset_belong_type,asset_belong_code,asset_belong_name,amount,asset_amount,not_depreciated_amount,total_depreciated_amount,asset_residual_amount,income_tax_amount,total_price_tax_amount,create_time,update_time,old_asset_belong_type,old_asset_belong_code,old_asset_belong_name FROM fms_bill.asset_card_detail WHERE account_set=%(account_set)s AND org_code=%(org_code)s AND billing_date>=%(month_start)s AND billing_date<%(next_month_start)s ORDER BY card_id,billing_date,id;

SELECT balance_id,org_code,account_book_code,fiscal_period,subject_code,accounting_dimension,currency_code,term_start_standard_currency_balance_debit start_debit,term_start_standard_currency_balance_credit start_credit,term_end_standard_currency_balance_debit end_debit,term_end_standard_currency_balance_credit end_credit,current_term_debit_standard_currency_amount current_debit,current_term_credit_standard_currency_amount current_credit FROM fms_bill.term_start_balance b WHERE account_set=%(account_set)s AND org_code=%(org_code)s AND account_book_code=%(account_book_code)s AND currency_code=%(currency)s AND fiscal_period IN (%(fiscal_period)s, %(next_fiscal_period)s) AND (subject_code LIKE '1601.%%' OR subject_code LIKE '1602.%%')
  AND EXISTS (SELECT 1 FROM fms_support.subject s WHERE s.account_set=b.account_set
              AND s.subject_code=b.subject_code AND s.is_last_level=1)
ORDER BY fiscal_period,subject_code,accounting_dimension,balance_id;

SELECT id,account_set,org_code,asset_card_code,asset_category_id,asset_name,asset_amount,total_depreciated_amount,not_depreciated_amount,asset_residual_amount,asset_belong_type,asset_belong_code,amortization_status,create_time,update_time FROM fms_bill.asset_card WHERE account_set=%(account_set)s AND org_code=%(org_code)s ORDER BY id;

SELECT id,card_id,detail_flow_id,account_set,push_status,handle_type,billing_date,org_code,asset_card_code,asset_code,asset_name,asset_category_id,asset_belong_type,asset_belong_code,asset_belong_name,amount,asset_amount,not_depreciated_amount,total_depreciated_amount,asset_residual_amount,income_tax_amount,total_price_tax_amount,create_time,update_time,old_asset_belong_type,old_asset_belong_code,old_asset_belong_name FROM fms_bill.asset_card_detail WHERE account_set=%(account_set)s AND org_code=%(org_code)s AND (billing_date<%(month_start)s OR billing_date>=%(next_month_start)s) ORDER BY card_id,billing_date,id;

SELECT v.voucher_id,v.fiscal_period,v.business_date,v.voucher_no,v.voucher_status,v.voucher_resource,v.resource_no,v.org_code,v.account_book_code,v.standard_currency_code,v.strategy_id,v.strategy_name,v.voucher_config_id,v.voucher_config_name,d.voucher_detail_id,d.subject_code,d.currency_code,d.accounting_dimension,d.resume,d.debit_standard_currency_amount,d.credit_standard_currency_amount FROM fms_bill.voucher v JOIN fms_bill.voucher_detail d ON d.voucher_id=v.voucher_id WHERE v.account_set=%(account_set)s AND v.fiscal_period=%(fiscal_period)s AND v.org_code=%(org_code)s
  AND v.account_book_code=%(account_book_code)s AND v.standard_currency_code=%(currency)s AND v.voucher_status IN (0,1,2,3) AND (d.subject_code LIKE '1601.%%' OR d.subject_code LIKE '1602.%%')
  AND EXISTS (SELECT 1 FROM fms_support.subject s WHERE s.account_set=v.account_set
              AND s.subject_code=d.subject_code AND s.is_last_level=1)
ORDER BY v.voucher_no,d.id;

SELECT account_set,org_code,account_book_code,fiscal_period,business_date_start,business_date_end,close_account_status,close_time
FROM fms_bill.term_end_close
WHERE account_set=%(account_set)s AND org_code=%(org_code)s AND account_book_code=%(account_book_code)s
  AND business_date_start=%(month_start)s;

SELECT r.id,r.batch_number,r.operation_number,r.order_id,r.voucher_resource
FROM fms_bill.order_merge_relation r
WHERE r.voucher_resource=22 AND r.batch_number IN ({batch_numbers})
ORDER BY r.batch_number,r.id;
