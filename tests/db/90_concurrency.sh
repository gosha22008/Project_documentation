#!/usr/bin/env bash
set -euo pipefail
export PGPASSWORD=postgres
DB=pdtest
PSQL=(psql -q -v ON_ERROR_STOP=1 -tA -U postgres -d "$DB")

"${PSQL[@]}" -c "delete from projects where code='T90-CONC'" >/dev/null

proj=$("${PSQL[@]}" -c "insert into projects(owner_org,name,code,oks_type,fno_group_code) values('test-org','Concurrency','T90-CONC','nonlinear','01.02') returning id")
stage=$("${PSQL[@]}" -c "insert into stages(project_id,name,stage_number) values('$proj','Stage',1) returning id")
doc=$("${PSQL[@]}" -c "insert into documents(project_id,code,title,doc_type,section_code) values('$proj','T90-АР','Concurrency doc','pd_section','АР') returning id")

for i in $(seq 1 10); do
  ("${PSQL[@]}" -c "insert into document_versions(document_id,project_id,stage_id,status,file_path,source_kind) values('$doc','$proj','$stage','draft','storage://t90/v$i.pdf','pdf')" >/dev/null 2>&1) &
done
wait

rows=$("${PSQL[@]}" -c "select count(*) from document_versions where document_id='$doc'")
nums=$("${PSQL[@]}" -c "select string_agg(version_number::text,',' order by version_number) from document_versions where document_id='$doc'")
dups=$("${PSQL[@]}" -c "select count(*) from (select version_number from document_versions where document_id='$doc' group by 1 having count(*)>1) x")
chain=$("${PSQL[@]}" -c "select count(*) from document_versions d join document_versions p on p.id=d.parent_version_id where d.document_id='$doc' and d.version_number > 1 and p.version_number = d.version_number-1")

echo "rows=$rows nums=$nums duplicate_numbers=$dups chain_links=$chain"
if [ "$rows" != "10" ] || [ "$dups" != "0" ] || [ "$chain" != "9" ]; then
  echo FAIL
  exit 1
fi
echo PASS
