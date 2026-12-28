/* Two-arm MMRM: REML, unstructured within-subject covariance, KR degrees of freedom.
   No random subject intercept. Treatment 1 is test, 2 is reference, so DIFFS is test minus reference. */
%macro fit_mmrm;
%local bad nctrl narms nsubj nobs nfit ncombo badarm mindf;
proc sql noprint;
 select count(*) into :bad trimmed from cohort
 where missing(&subject) or missing(&arm) or missing(&visit) or lengthn(&arm)>100;
 select count(distinct &arm),sum(&arm=&ref),count(distinct &subject)
 into :narms trimmed,:nctrl trimmed,:nsubj trimmed from cohort;
quit;
%if &bad %then %fail(VISIT_KEY);
%if &narms ne 2 or &nctrl=0 %then %fail(CONTROL);
proc sql;
 create table rows as
 select a.&subject as sid, a.&arm as groupname,1+(a.&arm=&ref) as trtn,
        v.vnum,a.&covar as rawx,a.&outcome as rawy
 from cohort a inner join sd_visits v on a.&visit=v.visit_name order by sid,vnum;
quit;
%step(visits);
data repeated;
 set rows;
 by sid vnum;
 if not first.vnum then do;put 'SD_FAIL:VISIT_KEY';abort cancel;end;
 x=input(rawx,?? best32.); y=input(rawy,?? best32.);
 if (not missing(rawx) and (missing(x) or lengthn(rawx)>32)) or
    (not missing(rawy) and (missing(y) or lengthn(rawy)>32)) then do;
   put 'SD_FAIL:BAD_NUMBER';abort cancel;
 end;
 eligible=(nmiss(x,y)=0);
run;
%step(eligible);
proc sql noprint;
 select count(*) into :badarm trimmed from
  (select &subject from cohort group by &subject having count(distinct &arm)>1) as invalid;
 select count(*) into :bad trimmed from
  (select sid from repeated group by sid
   having count(distinct x)>1 or (count(x)>0 and count(x)<count(*))) as varying;
 create table analysis as select * from repeated where eligible=1 order by sid,vnum;
 select count(*),count(distinct sid) into :nobs trimmed,:nfit trimmed from analysis;
 create table counts as
 select trtn,vnum,groupname,count(*) as n from analysis group by trtn,vnum,groupname;
 select count(*),min(n) into :ncombo trimmed,:mindf trimmed from counts;
quit;
%if &bad or &badarm %then %fail(VISIT_CONST);
%if &ncombo ne %eval(2*&nvis) %then %fail(VISIT_CELL);
%if &mindf<2 %then %fail(INSUFFICIENT);
proc sql;
 create table arm_totals as
 select 1+(&arm=&ref) as trtn, &arm as groupname, count(distinct &subject) as denom
 from cohort group by &arm;
 create table arm_analysis as
 select trtn, count(distinct sid) as nfit,count(*) as nobs from analysis group by trtn;
 create table by_arm as
 select a.*,b.nfit,b.nobs from arm_totals a inner join arm_analysis b on a.trtn=b.trtn order by a.trtn desc;
quit;
data mm_population;
 set by_arm;
 length c1-c5 $100;
 c1=groupname; c2=strip(put(denom,12.)); c3=strip(put(nfit,12.));
 c4=strip(put(denom-nfit,12.));c5=strip(put(nobs,12.));
run;
ods output LSMeans=lsm Diffs=diff ConvergenceStatus=conv CovParms=cov Nobs=used;
proc mixed data=analysis method=reml order=internal;
 class sid trtn vnum;
 model y=trtn vnum trtn*vnum x x*vnum / solution ddfm=kr;
 repeated vnum / subject=sid type=un;
 lsmeans trtn*vnum / diff cl alpha=0.05;
run;
%step(mixed);
%assert_obs(conv,1);
%assert_obs(cov,%eval(&nvis*(&nvis+1)/2));
%assert_obs(lsm,%eval(&nvis*2));
data _null_;
 set conv;
 if Status ne 0 or pdH ne 1 then do;put 'SD_FAIL:CONVERGENCE';abort cancel;end;
run;
data _null_;
 set used;
 if NObsUsed ne &nobs then do;put 'SD_FAIL:QUALITY';abort cancel;end;
run;
data _null_;
 set cov;
 if missing(estimate) then do;put 'SD_FAIL:CONVERGENCE';abort cancel;end;
run;
proc sql;
 create table estimates as
 select v.visit_name,m.vnum,m.trtn,c.groupname,c.n,m.Estimate,m.StdErr,m.Lower,m.Upper
 from lsm m inner join counts c on m.trtn=c.trtn and m.vnum=c.vnum
 inner join sd_visits v on m.vnum=v.vnum order by m.vnum,m.trtn desc;
 create table contrasts as
 select v.visit_name,d.vnum,d.Estimate,d.StdErr,d.df,d.tvalue,d.probt,d.lower,d.upper,
        t.estimate-r.estimate as checkdiff
 from diff d inner join sd_visits v on d.vnum=v.vnum
 inner join lsm t on d.vnum=t.vnum and t.trtn=1
 inner join lsm r on d.vnum=r.vnum and r.trtn=2
 where d.trtn=1 and d._trtn=2 and d.vnum=d._vnum order by d.vnum;
quit;
%step(effects);
%assert_obs(estimates,%eval(&nvis*2));
%assert_obs(contrasts,&nvis);
data mm_lsmeans;
 set estimates;
 length c1 $256 c2-c7 $100;
 if nmiss(estimate,stderr,lower,upper)>0 or stderr<=0 then do;
     put 'SD_FAIL:SINGULAR';abort cancel;
 end;
 c1=visit_name;c2=groupname;c3=strip(put(n,12.));
 c4=%fmt(estimate,16.4);c5=%fmt(stderr,16.4);c6=%fmt(lower,16.4);c7=%fmt(upper,16.4);
run;
data mm_contrasts;
 set contrasts;
 if nmiss(estimate,stderr,df,tvalue,probt,lower,upper,checkdiff)>0 or stderr<=0 or df<=0 or
    probt<0 or probt>1 or lower>estimate or estimate>upper or
    abs(estimate-checkdiff)>1e-8*max(1,abs(estimate)) then do;
   put 'SD_FAIL:QUALITY';abort cancel;
 end;
 length c1 $256 c2-c7 $100;
 c1=visit_name;c2=%fmt(estimate,16.4);c3=%fmt(stderr,16.4);c4=%fmt(df,16.2);
 c5=%fmt(lower,16.4);c6=%fmt(upper,16.4);c7=%pvalue(probt);
run;
data metrics;
 set contrasts(where=(vnum=&target));
 length label $100 value $200;
 %metric(纳入人数,put(&nfit,12.));%metric(目标访视均值差,%fmt(estimate));
 %metric(95% CI,catx(' ',%fmt(lower),'至',%fmt(upper)));
 %metric(双侧 P,%pvalue(probt));
run;
data numbers;
 set contrasts(where=(vnum=&target));
 length key $32 raw 8;
 %number(subjects,&nfit); %number(observations,&nobs);%number(population,&nsubj);
 %number(difference,estimate);%number(se,stderr);%number(df,df);%number(t,tvalue);
 %number(lower,lower);%number(upper,upper);%number(p,probt);
run;
%dump(contrasts,vnum Estimate :best32. StdErr :best32. DF :best32. tValue :best32. Probt :best32. Lower :best32. Upper :best32.);
%dump(estimates,vnum trtn n Estimate :best32. StdErr :best32. Lower :best32. Upper :best32.);
%dump(cov,CovParm Estimate :best32.);
%dump(conv,Status pdH Reason);
%mend;
%fit_mmrm;
