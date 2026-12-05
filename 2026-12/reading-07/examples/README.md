# Minimal example (EXAMPLE ONLY - synthetic data, not a test case, not an answer)

`example_case.json` holds 8 fictional polymer records (DOI `10.0000/example.1` does not exist) with typical dirt:
a lower-case name (`pmma`), a property abbreviation (`Tg`), a decimal comma in Kelvin (`378,2 K`), `±`, `N/A`,
scientific notation, the same molecular weight in g/mol and kg/mol, and two Tg values for PS from the same table.

```bash
mkdir -p /tmp/ex/work /tmp/ex/out
python3 ../scripts/clean.py inspect --case example_case.json --work /tmp/ex/work --out /tmp/ex/out
# edit /tmp/ex/work/config.auto.json -> /tmp/ex/work/config.json: "target_units": {"glass transition temperature": "°C"}
python3 ../scripts/clean.py run --case example_case.json --work /tmp/ex/work --out /tmp/ex/out
python3 ../scripts/check_output.py --case example_case.json --out /tmp/ex/out
```

Illustrative output (EXAMPLE, produced by clean.py 3.2.1 on the file above):

```
$ clean.py run
OK rows=8 stats=5 held_out=2 dup_groups=1 excluded=1 conflicts=1 candidates=1 changes=9 reviews=4 located=0/8 status=answered
$ review_queue.csv
review_id,rule_id,severity,row_ids,field,issue,observed,suggestion,why_not_automatic
Q001,R52,high,"[""E3"", ""E4""]",value,conflicting values for the same source/material/property/context,100 ± 2 °C vs 95 °C,both kept; adjudicate from the paper (literal conversion cannot decide). Doc
Q002,R53,medium,"[""E1"", ""E2""]",row,candidate duplicate (values equal only at the coarser precision),"105 °C [Table 1] vs 378,2 K [Tab. 1]",not merged; confirm whether this is the same measurement,
Q003,R56,info,"[""E3"", ""E4"", ""E5""]",row,repeat measurements kept as separate rows (not duplicates),PS / glass transition temperature; differing condition(s): method,"decision record, no action ne
Q004,R20,low,"[""E6""]",value,value missing in the extraction; kept empty (nothing imputed),raw 'N/A' | Table 1,a human may fill it from the paper and re-run; ...
$ change_log.csv (first rows)
change_id,row_id,table,field,before,after,rule_id,note
X0001,E2,T1,value,"378,2",378.2,R22,decimal mark 'inferred'
X0002,E3,T1,uncertainty,100 ± 2,2,R27,uncertainty split
X0003,E6,T1,value,N/A,,R20,"missing token kept empty, nothing imputed"
X0004,E7,T1,value,1.2×10^5,120000,R24,scientific notation
X0005,E2,T1,material,pmma,PMMA,R40,same normalised key 'pmma'
$ cleaned_table.csv (selected columns)
row_id,include_in_stats,dup_status,duplicate_of,material,property,value,uncertainty,unit,value_raw,unit_raw,rule_ids
E1,1,candidate,,PMMA,glass transition temperature,105,,°C,105,°C,R53
E2,0,probable_duplicate,E1,PMMA,glass transition temperature,105.1,,°C,378,2,K,R22;R31;R40;R41;R53;R55
E3,1,conflict,,PS,glass transition temperature,100,2,°C,100 ± 2,°C,R27;R52
E4,1,conflict,,PS,glass transition temperature,95,,°C,95,°C,R52
E5,1,unique,,PS,glass transition temperature,104,,°C,104,°C,
E6,0,unique,,PC,glass transition temperature,,,°C,N/A,°C,R20;R55
E7,1,representative,,PS,molecular weight,120000,,g/mol,1.2×10^5,g/mol,R24
E8,0,duplicate,E7,PS,molecular weight,120000,,g/mol,120,kg/mol,R31;R50
```

Reading it: E8 (`120 kg/mol`) is a duplicate of E7 after R24+R31 and is excluded from statistics; E3/E4 disagree
under identical conditions, so both stay and the conflict goes to review (R52); E1/E2 agree only at three
significant figures after the K -> °C conversion, so they are a candidate (R53): not merged, but the later row E2 is held out of statistics (R55) until confirmed; E5 (DMA) is a repeat
measurement by another method and stays separate; E6 stays empty, is held out of statistics and is listed for a human (Q004).
