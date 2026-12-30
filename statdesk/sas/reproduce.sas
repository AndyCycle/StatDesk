/* Exact verification of frozen result rows in the same order. */
/* The reporting ODS destinations have closed. PROC COMPARE needs an active destination on SAS 9.4. */
ods listing;
%macro sd_lines(source,ds);
 data &ds(compress=char);
  length line $32767;
  infile "&source..tsv" encoding='utf-8' truncover lrecl=32767 length=bytes;
  input;
  if bytes>=32767 then do;put 'SD_FAIL:REPRO';abort cancel;end;
  line=_infile_;
 run;
 %step(read_&ds);
%mend;
%macro sd_compare(ds);
 %local code;
 %sd_lines(ref_&ds,sd_original);
 %sd_lines(&ds,sd_repeated);
 proc compare base=sd_original compare=sd_repeated method=absolute criterion=0 noprint;
  var line;
 run;
 %let code=&sysinfo;
 %if &code ne 0 %then %do;
   %put SD_DIFF &ds SYSINFO=&code;
   %fail(REPRO);
 %end;
 %put SD_MATCH &ds SYSINFO=&code;
 %step(compare_&ds);
%mend;
