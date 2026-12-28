/* Column profile: all counts and missing rates are calculated by SAS. */
%macro profile(ds,table,vars);
  proc sql;
    create table sd_profile(col char(8), n num, distinct_n num, missing_n num, numeric_n num, missrate num);
  quit;
  %local i v;
  data sd_check;
    set &ds;
    %do i=1 %to %sysfunc(countw(&vars));
      %let v=%scan(&vars,&i);
      valid&i=(not missing(&v) and lengthn(&v)<=32 and not missing(input(&v,?? best32.)));
    %end;
  run;
  %do i=1 %to %sysfunc(countw(&vars));
    %let v=%scan(&vars,&i);
    proc sql noprint;
      insert into sd_profile
      select "&v",count(*),count(distinct &v),sum(missing(&v)),
             sum(valid&i),
             100*sum(missing(&v))/count(*)
      from sd_check;
    quit;
  %end;
  %step(profile);
  data _null_;
    set sd_profile end=eof;
    file "profile&table..tsv" encoding='utf-8' dsd dlm='09'x;
    is_numeric=(numeric_n>0 and numeric_n+missing_n=n);
    put col n distinct_n missing_n is_numeric missrate :best32.;
    total+missing_n;
    if eof then do;
      file "summary&table..tsv" encoding='utf-8' dsd dlm='09'x;
      put n _n_ total;
    end;
  run;
  %step(dictionary);
%mend;
