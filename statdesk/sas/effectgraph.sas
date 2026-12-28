data effectplot;
 set effect;
 length contrast $60;
 contrast='95% CI';
run;
ods listing gpath='.' style=htmlblue image_dpi=150;
ods graphics on / reset=all imagefmt=png imagename="figure" width=8in height=2.65in noborder;
title2 font="Microsoft YaHei" height=11pt __EFFECT_TITLE__;
proc sgplot data=effectplot noborder;
 refline 0 / axis=x lineattrs=(pattern=shortdash thickness=1 color=cx789298);
 scatter x=estimate y=contrast / xerrorlower=lower xerrorupper=upper
  markerattrs=(symbol=circlefilled color=cx146D73 size=11)
  errorbarattrs=(color=cx146D73 thickness=2.8);
 xaxis grid label=__XLABEL__ labelattrs=(family="Microsoft YaHei" size=10);
 yaxis display=(noline noticks nolabel);
run;
%step(sgplot);
ods graphics off;
ods listing close;
title;footnote;
