  0       JSR            8                              
  6       RET                                           
  8       RSADD.I                                       
  10      CONST.I        0                              
  16      CPDOWNSP       -8, 4                          
  24      MOVSP          -4                             
  30      RSADD.I                                       
  32      CONST.I        1                              
  38      CPDOWNSP       -8, 4                          
  46      MOVSP          -4                             
  52      RSADD.I                                       
  54      CONST.I        2                              
  60      CPDOWNSP       -8, 4                          
  68      MOVSP          -4                             
  74      RSADD.I                                       
  76      CONST.I        3                              
  82      CPDOWNSP       -8, 4                          
  90      MOVSP          -4                             
  96      RSADD.I                                       
  98      CONST.I        1                              
  104     CPDOWNSP       -8, 4                          
  112     MOVSP          -4                             
  118     RSADD.I                                       
  120     CONST.I        2                              
  126     CPDOWNSP       -8, 4                          
  134     MOVSP          -4                             
  140     RSADD.I                                       
  142     CONST.I        4                              
  148     CPDOWNSP       -8, 4                          
  156     MOVSP          -4                             
  162     RSADD.I                                       
  164     CONST.I        8                              
  170     CPDOWNSP       -8, 4                          
  178     MOVSP          -4                             
  184     RSADD.I                                       
  186     CONST.I        16                             
  192     CPDOWNSP       -8, 4                          
  200     MOVSP          -4                             
  206     RSADD.I                                       
  208     CONST.I        0                              
  214     CPDOWNSP       -8, 4                          
  222     MOVSP          -4                             
  228     RSADD.I                                       
  230     CONST.I        0                              
  236     CPDOWNSP       -8, 4                          
  244     MOVSP          -4                             
  250     RSADD.I                                       
  252     CONST.I        1                              
  258     CPDOWNSP       -8, 4                          
  266     MOVSP          -4                             
  272     RSADD.I                                       
  274     CONST.I        2                              
  280     CPDOWNSP       -8, 4                          
  288     MOVSP          -4                             
  294     RSADD.I                                       
  296     CONST.I        3                              
  302     CPDOWNSP       -8, 4                          
  310     MOVSP          -4                             
  316     RSADD.I                                       
  318     CONST.I        4                              
  324     CPDOWNSP       -8, 4                          
  332     MOVSP          -4                             
  338     SAVEBP                                        
  340     JSR            356                            
  346     RESTOREBP                                     
  348     MOVSP          -60                            
  354     RET                                           
  356     RSADD.I                                       
  358     RSADD.I                                       
  360     RSADD.I                                       
  362     RSADD.S                                       
  364     RSADD.S                                       
  366     RSADD.I                                       
  368     RSADD.F                                       
  370     RSADD.S                                       
  372     RSADD.I                                       
  374     RSADD.I                                       
  376     RSADD.I                                       
  378     RSADD.I                                       
  380     RSADD.F                                       
  382     RSADD.S                                       
  384     RSADD.I                                       
  386     RSADD.I                                       
  388     RSADD.I                                       
  390     RSADD.I                                       
  392     RSADD.I                                       
  394     RSADD.I                                       
  396     RSADD.S                                       
  398     RSADD.S                                       
  400     RSADD.I                                       
  402     RSADD.F                                       
  404     RSADD.S                                       
  406     RSADD.I                                       
  408     RSADD.I                                       
  410     RSADD.I                                       
  412     RSADD.I                                       
  414     RSADD.F                                       
  416     RSADD.S                                       
  418     RSADD.I                                       
  420     RSADD.I                                       
  422     RSADD.I                                       
  424     JSR            19691                          
  430     CPDOWNSP       -136, 68                       
  438     MOVSP          -68                            
  444     RSADD.S                                       
  446     CPTOPSP        -72, 68                        
  454     DESTRUCT       68, 12, 4                      
  462     CPDOWNSP       -8, 4                          
  470     MOVSP          -4                             
  476     RSADD.S                                       
  478     RSADD.S                                       
  480     RSADD.O                                       
  482     CONST.O        0x00000000                     
  488     CPDOWNSP       -8, 4                          
  496     MOVSP          -4                             
  502     RSADD.E0                                      
  504     RSADD.S                                       
  506     CPTOPSP        -24, 4                         
  514     JSR            20410                          
  520     CPDOWNSP       -20, 4                         
  528     MOVSP          -4                             
  534     RSADD.S                                       
  536     CPTOPSP        -20, 4                         
  544     CPTOPSP        -28, 4                         
  552     JSR            20668                          
  558     CPDOWNSP       -24, 4                         
  566     MOVSP          -4                             
  572     CPTOPSP        -20, 4                         
  580     CPDOWNSP       -80, 4                         
  588     MOVSP          -4                             
  594     CPTOPSP        -88, 68                        
  602     JSR            20859                          
  608     CPTOPSP        -16, 4                         
  616     ACTION         GetStringLength                
  621     CONST.I        2                              
  627     LT.II                                         
  629     JZ             697                            
  635     CONST.S        "00"                           
  641     CPDOWNSP       -20, 4                         
  649     MOVSP          -4                             
  655     CONST.S        ""                             
  659     CPDOWNSP       -80, 4                         
  667     MOVSP          -4                             
  673     CONST.S        ""                             
  677     CPDOWNSP       -24, 4                         
  685     MOVSP          -4                             
  691     JMP            697                            
  697     RSADD.S                                       
  699     CONST.I        1                              
  705     CPTOPSP        -24, 4                         
  713     ACTION         GetStringLeft                  
  718     CPDOWNSP       -8, 4                          
  726     MOVSP          -4                             
  732     RSADD.S                                       
  734     CONST.I        2                              
  740     CPTOPSP        -28, 4                         
  748     ACTION         GetStringLeft                  
  753     CPDOWNSP       -8, 4                          
  761     MOVSP          -4                             
  767     RSADD.S                                       
  769     CONST.S        ""                             
  773     CPDOWNSP       -8, 4                          
  781     MOVSP          -4                             
  787     RSADD.S                                       
  789     CONST.I        1                              
  795     CPTOPSP        -36, 4                         
  803     ACTION         GetStringRight                 
  808     CPDOWNSP       -8, 4                          
  816     MOVSP          -4                             
  822     RSADD.I                                       
  824     CPTOPSP        -8, 4                          
  832     ACTION         StringToInt                    
  837     CPDOWNSP       -8, 4                          
  845     MOVSP          -4                             
  851     CPTOPSP        -36, 4                         
  859     ACTION         GetStringLength                
  864     CONST.I        3                              
  870     GT.II                                         
  872     JZ             917                            
  878     CONST.I        4                              
  884     CPTOPSP        -40, 4                         
  892     ACTION         GetStringLeft                  
  897     CPDOWNSP       -16, 4                         
  905     MOVSP          -4                             
  911     JMP            917                            
  917     CONST.I        0                              
  923     CPDOWNSP       -108, 4                        
  931     MOVSP          -4                             
  937     CONST.I        0                              
  943     JZ             997                            
  949     CONST.O        0x00000000                     
  955     ACTION         GetTag                         
  960     CONST.S        " Command:"                    
  973     ADD.SS                                        
  975     CPTOPSP        -40, 4                         
  983     ADD.SS                                        
  985     JSR            21544                          
  991     JMP            997                            
  997     CONST.S        ""                             
  1001    CPDOWNSP       -60, 4                         
  1009    MOVSP          -4                             
  1015    CPTOPSP        -12, 4                         
  1023    CONST.S        "NONE"                         
  1031    EQUAL.SS                                      
  1033    CPTOPSP        -4, 4                          
  1041    JZ             1061                           
  1047    CPTOPSP        -4, 4                          
  1055    JMP            1077                           
  1061    CPTOPSP        -20, 4                         
  1069    CONST.S        "00"                           
  1075    EQUAL.SS                                      
  1077    LOGOR.II                                      
  1079    JZ             1133                           
  1085    CPTOPBP        -8, 4                          
  1093    CPDOWNSP       -56, 4                         
  1101    MOVSP          -4                             
  1107    CONST.I        0                              
  1113    CPDOWNSP       -104, 4                        
  1121    MOVSP          -4                             
  1127    JMP            12078                          
  1133    NOP                                           
  1135    CPTOPSP        -20, 4                         
  1143    CONST.S        "#"                            
  1148    EQUAL.SS                                      
  1150    JZ             1286                           
  1156    CPTOPBP        -8, 4                          
  1164    CPDOWNSP       -56, 4                         
  1172    MOVSP          -4                             
  1178    CONST.I        1                              
  1184    CPDOWNSP       -104, 4                        
  1192    MOVSP          -4                             
  1198    CPTOPSP        -108, 68                       
  1206    JSR            20859                          
  1212    CPTOPSP        -36, 4                         
  1220    JSR            22384                          
  1226    RSADD.I                                       
  1228    RSADD.I                                       
  1230    RSADD.I                                       
  1232    RSADD.S                                       
  1234    RSADD.S                                       
  1236    RSADD.I                                       
  1238    RSADD.F                                       
  1240    RSADD.S                                       
  1242    RSADD.I                                       
  1244    RSADD.I                                       
  1246    RSADD.I                                       
  1248    RSADD.I                                       
  1250    RSADD.F                                       
  1252    RSADD.S                                       
  1254    RSADD.I                                       
  1256    RSADD.I                                       
  1258    RSADD.I                                       
  1260    JSR            19691                          
  1266    CPDOWNSP       -176, 68                       
  1274    MOVSP          -68                            
  1280    JMP            12078                          
  1286    NOP                                           
  1288    CPTOPSP        -36, 4                         
  1296    CONST.S        "SIT"                          
  1303    EQUAL.SS                                      
  1305    CPTOPSP        -4, 4                          
  1313    JZ             1333                           
  1319    CPTOPSP        -4, 4                          
  1327    JMP            1349                           
  1333    CPTOPSP        -40, 4                         
  1341    CONST.S        "SI"                           
  1347    EQUAL.SS                                      
  1349    LOGOR.II                                      
  1351    JZ             1411                           
  1357    CPTOPBP        -12, 4                         
  1365    CPDOWNSP       -56, 4                         
  1373    MOVSP          -4                             
  1379    CONST.I        10                             
  1385    CPDOWNSP       -104, 4                        
  1393    MOVSP          -4                             
  1399    JSR            23051                          
  1405    JMP            12078                          
  1411    NOP                                           
  1413    CPTOPSP        -36, 4                         
  1421    CONST.S        "SITC"                         
  1429    EQUAL.SS                                      
  1431    CPTOPSP        -4, 4                          
  1439    JZ             1459                           
  1445    CPTOPSP        -4, 4                          
  1453    JMP            1475                           
  1459    CPTOPSP        -40, 4                         
  1467    CONST.S        "SC"                           
  1473    EQUAL.SS                                      
  1475    LOGOR.II                                      
  1477    JZ             1554                           
  1483    CPTOPBP        -4, 4                          
  1491    CPDOWNSP       -56, 4                         
  1499    MOVSP          -4                             
  1505    CONST.I        4                              
  1511    CPDOWNSP       -104, 4                        
  1519    MOVSP          -4                             
  1525    CONST.F        60                             
  1531    CONST.F        1                              
  1537    CONST.I        7                              
  1543    ACTION         ActionPlayAnimation            
  1548    JMP            12078                          
  1554    NOP                                           
  1556    CPTOPSP        -36, 4                         
  1564    CONST.S        "USE"                          
  1571    EQUAL.SS                                      
  1573    CPTOPSP        -4, 4                          
  1581    JZ             1601                           
  1587    CPTOPSP        -4, 4                          
  1595    JMP            1617                           
  1601    CPTOPSP        -40, 4                         
  1609    CONST.S        "US"                           
  1615    EQUAL.SS                                      
  1617    LOGOR.II                                      
  1619    JZ             1728                           
  1625    CPTOPBP        -12, 4                         
  1633    CPDOWNSP       -56, 4                         
  1641    MOVSP          -4                             
  1647    CONST.I        3                              
  1653    CPDOWNSP       -104, 4                        
  1661    MOVSP          -4                             
  1667    CONST.O        0x00000000                     
  1673    ACTION         GetTag                         
  1678    CONST.S        " USE PLACEABLE"..26           
  1708    ADD.SS                                        
  1710    JSR            21544                          
  1716    JSR            24279                          
  1722    JMP            12078                          
  1728    NOP                                           
  1730    CPTOPSP        -36, 4                         
  1738    CONST.S        "TALK"                         
  1746    EQUAL.SS                                      
  1748    CPTOPSP        -4, 4                          
  1756    JZ             1776                           
  1762    CPTOPSP        -4, 4                          
  1770    JMP            1792                           
  1776    CPTOPSP        -40, 4                         
  1784    CONST.S        "TA"                           
  1790    EQUAL.SS                                      
  1792    LOGOR.II                                      
  1794    JZ             1860                           
  1800    CPTOPBP        -20, 4                         
  1808    CPDOWNSP       -56, 4                         
  1816    MOVSP          -4                             
  1822    CONST.I        2                              
  1828    CPDOWNSP       -104, 4                        
  1836    MOVSP          -4                             
  1842    CONST.I        0                              
  1848    JSR            24829                          
  1854    JMP            12078                          
  1860    NOP                                           
  1862    CPTOPSP        -36, 4                         
  1870    CONST.S        "TANM"                         
  1878    EQUAL.SS                                      
  1880    CPTOPSP        -4, 4                          
  1888    JZ             1908                           
  1894    CPTOPSP        -4, 4                          
  1902    JMP            1924                           
  1908    CPTOPSP        -40, 4                         
  1916    CONST.S        "TN"                           
  1922    EQUAL.SS                                      
  1924    LOGOR.II                                      
  1926    JZ             1992                           
  1932    CPTOPBP        -20, 4                         
  1940    CPDOWNSP       -56, 4                         
  1948    MOVSP          -4                             
  1954    CONST.I        2                              
  1960    CPDOWNSP       -104, 4                        
  1968    MOVSP          -4                             
  1974    CONST.I        1                              
  1980    JSR            24829                          
  1986    JMP            12078                          
  1992    NOP                                           
  1994    CPTOPSP        -36, 4                         
  2002    CONST.S        "TAFO"                         
  2010    EQUAL.SS                                      
  2012    CPTOPSP        -4, 4                          
  2020    JZ             2040                           
  2026    CPTOPSP        -4, 4                          
  2034    JMP            2056                           
  2040    CPTOPSP        -40, 4                         
  2048    CONST.S        "TF"                           
  2054    EQUAL.SS                                      
  2056    LOGOR.II                                      
  2058    JZ             2124                           
  2064    CPTOPBP        -20, 4                         
  2072    CPDOWNSP       -56, 4                         
  2080    MOVSP          -4                             
  2086    CONST.I        2                              
  2092    CPDOWNSP       -104, 4                        
  2100    MOVSP          -4                             
  2106    CONST.I        2                              
  2112    JSR            24829                          
  2118    JMP            12078                          
  2124    NOP                                           
  2126    CPTOPSP        -36, 4                         
  2134    CONST.S        "TAPL"                         
  2142    EQUAL.SS                                      
  2144    CPTOPSP        -4, 4                          
  2152    JZ             2172                           
  2158    CPTOPSP        -4, 4                          
  2166    JMP            2188                           
  2172    CPTOPSP        -40, 4                         
  2180    CONST.S        "TP"                           
  2186    EQUAL.SS                                      
  2188    LOGOR.II                                      
  2190    JZ             2256                           
  2196    CPTOPBP        -20, 4                         
  2204    CPDOWNSP       -56, 4                         
  2212    MOVSP          -4                             
  2218    CONST.I        2                              
  2224    CPDOWNSP       -104, 4                        
  2232    MOVSP          -4                             
  2238    CONST.I        3                              
  2244    JSR            24829                          
  2250    JMP            12078                          
  2256    NOP                                           
  2258    CPTOPSP        -36, 4                         
  2266    CONST.S        "TALA"                         
  2274    EQUAL.SS                                      
  2276    CPTOPSP        -4, 4                          
  2284    JZ             2304                           
  2290    CPTOPSP        -4, 4                          
  2298    JMP            2320                           
  2304    CPTOPSP        -40, 4                         
  2312    CONST.S        "TL"                           
  2318    EQUAL.SS                                      
  2320    LOGOR.II                                      
  2322    JZ             2388                           
  2328    CPTOPBP        -20, 4                         
  2336    CPDOWNSP       -56, 4                         
  2344    MOVSP          -4                             
  2350    CONST.I        2                              
  2356    CPDOWNSP       -104, 4                        
  2364    MOVSP          -4                             
  2370    CONST.I        4                              
  2376    JSR            24829                          
  2382    JMP            12078                          
  2388    NOP                                           
  2390    CPTOPSP        -36, 4                         
  2398    CONST.S        "SLEP"                         
  2406    EQUAL.SS                                      
  2408    CPTOPSP        -4, 4                          
  2416    JZ             2436                           
  2422    CPTOPSP        -4, 4                          
  2430    JMP            2452                           
  2436    CPTOPSP        -40, 4                         
  2444    CONST.S        "SL"                           
  2450    EQUAL.SS                                      
  2452    LOGOR.II                                      
  2454    JZ             2514                           
  2460    CPTOPBP        -12, 4                         
  2468    CPDOWNSP       -56, 4                         
  2476    MOVSP          -4                             
  2482    CONST.I        10                             
  2488    CPDOWNSP       -104, 4                        
  2496    MOVSP          -4                             
  2502    JSR            25630                          
  2508    JMP            12078                          
  2514    NOP                                           
  2516    CPTOPSP        -36, 4                         
  2524    CONST.S        "REST"                         
  2532    EQUAL.SS                                      
  2534    CPTOPSP        -4, 4                          
  2542    JZ             2562                           
  2548    CPTOPSP        -4, 4                          
  2556    JMP            2578                           
  2562    CPTOPSP        -40, 4                         
  2570    CONST.S        "RS"                           
  2576    EQUAL.SS                                      
  2578    LOGOR.II                                      
  2580    JZ             2640                           
  2586    CPTOPBP        -12, 4                         
  2594    CPDOWNSP       -56, 4                         
  2602    MOVSP          -4                             
  2608    CONST.I        10                             
  2614    CPDOWNSP       -104, 4                        
  2622    MOVSP          -4                             
  2628    JSR            25965                          
  2634    JMP            12078                          
  2640    NOP                                           
  2642    CPTOPSP        -36, 4                         
  2650    CONST.S        "SALT"                         
  2658    EQUAL.SS                                      
  2660    CPTOPSP        -4, 4                          
  2668    JZ             2688                           
  2674    CPTOPSP        -4, 4                          
  2682    JMP            2704                           
  2688    CPTOPSP        -40, 4                         
  2696    CONST.S        "SA"                           
  2702    EQUAL.SS                                      
  2704    LOGOR.II                                      
  2706    JZ             2783                           
  2712    CPTOPBP        -8, 4                          
  2720    CPDOWNSP       -56, 4                         
  2728    MOVSP          -4                             
  2734    CONST.I        1                              
  2740    CPDOWNSP       -104, 4                        
  2748    MOVSP          -4                             
  2754    CONST.F        2                              
  2760    CONST.F        1                              
  2766    CONST.I        104                            
  2772    ACTION         ActionPlayAnimation            
  2777    JMP            12078                          
  2783    NOP                                           
  2785    CPTOPSP        -36, 4                         
  2793    CONST.S        "CLEN"                         
  2801    EQUAL.SS                                      
  2803    CPTOPSP        -4, 4                          
  2811    JZ             2831                           
  2817    CPTOPSP        -4, 4                          
  2825    JMP            2847                           
  2831    CPTOPSP        -40, 4                         
  2839    CONST.S        "CL"                           
  2845    EQUAL.SS                                      
  2847    LOGOR.II                                      
  2849    JZ             2909                           
  2855    CPTOPBP        -20, 4                         
  2863    CPDOWNSP       -56, 4                         
  2871    MOVSP          -4                             
  2877    CONST.I        3                              
  2883    CPDOWNSP       -104, 4                        
  2891    MOVSP          -4                             
  2897    JSR            26060                          
  2903    JMP            12078                          
  2909    NOP                                           
  2911    CPTOPSP        -36, 4                         
  2919    CONST.S        "CLOS"                         
  2927    EQUAL.SS                                      
  2929    CPTOPSP        -4, 4                          
  2937    JZ             2957                           
  2943    CPTOPSP        -4, 4                          
  2951    JMP            2973                           
  2957    CPTOPSP        -40, 4                         
  2965    CONST.S        "CD"                           
  2971    EQUAL.SS                                      
  2973    LOGOR.II                                      
  2975    JZ             3035                           
  2981    CPTOPBP        -20, 4                         
  2989    CPDOWNSP       -56, 4                         
  2997    MOVSP          -4                             
  3003    CONST.I        2                              
  3009    CPDOWNSP       -104, 4                        
  3017    MOVSP          -4                             
  3023    JSR            26426                          
  3029    JMP            12078                          
  3035    NOP                                           
  3037    CPTOPSP        -36, 4                         
  3045    CONST.S        "CLLD"                         
  3053    EQUAL.SS                                      
  3055    CPTOPSP        -4, 4                          
  3063    JZ             3083                           
  3069    CPTOPSP        -4, 4                          
  3077    JMP            3099                           
  3083    CPTOPSP        -40, 4                         
  3091    CONST.S        "CC"                           
  3097    EQUAL.SS                                      
  3099    LOGOR.II                                      
  3101    JZ             3161                           
  3107    CPTOPBP        -20, 4                         
  3115    CPDOWNSP       -56, 4                         
  3123    MOVSP          -4                             
  3129    CONST.I        2                              
  3135    CPDOWNSP       -104, 4                        
  3143    MOVSP          -4                             
  3149    JSR            26706                          
  3155    JMP            12078                          
  3161    NOP                                           
  3163    CPTOPSP        -36, 4                         
  3171    CONST.S        "PICK"                         
  3179    EQUAL.SS                                      
  3181    CPTOPSP        -4, 4                          
  3189    JZ             3209                           
  3195    CPTOPSP        -4, 4                          
  3203    JMP            3225                           
  3209    CPTOPSP        -40, 4                         
  3217    CONST.S        "PP"                           
  3223    EQUAL.SS                                      
  3225    LOGOR.II                                      
  3227    JZ             3287                           
  3233    CPTOPBP        -20, 4                         
  3241    CPDOWNSP       -56, 4                         
  3249    MOVSP          -4                             
  3255    CONST.I        3                              
  3261    CPDOWNSP       -104, 4                        
  3269    MOVSP          -4                             
  3275    JSR            27159                          
  3281    JMP            12078                          
  3287    NOP                                           
  3289    CPTOPSP        -36, 4                         
  3297    CONST.S        "DRIN"                         
  3305    EQUAL.SS                                      
  3307    CPTOPSP        -4, 4                          
  3315    JZ             3335                           
  3321    CPTOPSP        -4, 4                          
  3329    JMP            3351                           
  3335    CPTOPSP        -40, 4                         
  3343    CONST.S        "DR"                           
  3349    EQUAL.SS                                      
  3351    LOGOR.II                                      
  3353    JZ             3430                           
  3359    CPTOPBP        -8, 4                          
  3367    CPDOWNSP       -56, 4                         
  3375    MOVSP          -4                             
  3381    CONST.I        1                              
  3387    CPDOWNSP       -104, 4                        
  3395    MOVSP          -4                             
  3401    CONST.F        4                              
  3407    CONST.F        1                              
  3413    CONST.I        113                            
  3419    ACTION         ActionPlayAnimation            
  3424    JMP            12078                          
  3430    NOP                                           
  3432    CPTOPSP        -36, 4                         
  3440    CONST.S        "INN"                          
  3447    EQUAL.SS                                      
  3449    CPTOPSP        -4, 4                          
  3457    JZ             3477                           
  3463    CPTOPSP        -4, 4                          
  3471    JMP            3493                           
  3477    CPTOPSP        -40, 4                         
  3485    CONST.S        "IN"                           
  3491    EQUAL.SS                                      
  3493    LOGOR.II                                      
  3495    JZ             3555                           
  3501    CPTOPBP        -20, 4                         
  3509    CPDOWNSP       -56, 4                         
  3517    MOVSP          -4                             
  3523    CONST.I        3                              
  3529    CPDOWNSP       -104, 4                        
  3537    MOVSP          -4                             
  3543    JSR            28639                          
  3549    JMP            12078                          
  3555    NOP                                           
  3557    CPTOPSP        -36, 4                         
  3565    CONST.S        "READ"                         
  3573    EQUAL.SS                                      
  3575    CPTOPSP        -4, 4                          
  3583    JZ             3603                           
  3589    CPTOPSP        -4, 4                          
  3597    JMP            3619                           
  3603    CPTOPSP        -40, 4                         
  3611    CONST.S        "RD"                           
  3617    EQUAL.SS                                      
  3619    LOGOR.II                                      
  3621    JZ             3698                           
  3627    CPTOPBP        -8, 4                          
  3635    CPDOWNSP       -56, 4                         
  3643    MOVSP          -4                             
  3649    CONST.I        1                              
  3655    CPDOWNSP       -104, 4                        
  3663    MOVSP          -4                             
  3669    CONST.F        4                              
  3675    CONST.F        1                              
  3681    CONST.I        112                            
  3687    ACTION         ActionPlayAnimation            
  3692    JMP            12078                          
  3698    NOP                                           
  3700    CPTOPSP        -36, 4                         
  3708    CONST.S        "LOW"                          
  3715    EQUAL.SS                                      
  3717    CPTOPSP        -4, 4                          
  3725    JZ             3745                           
  3731    CPTOPSP        -4, 4                          
  3739    JMP            3761                           
  3745    CPTOPSP        -40, 4                         
  3753    CONST.S        "LW"                           
  3759    EQUAL.SS                                      
  3761    LOGOR.II                                      
  3763    JZ             3840                           
  3769    CPTOPBP        -8, 4                          
  3777    CPDOWNSP       -56, 4                         
  3785    MOVSP          -4                             
  3791    CONST.I        2                              
  3797    CPDOWNSP       -104, 4                        
  3805    MOVSP          -4                             
  3811    CONST.F        4                              
  3817    CONST.F        1                              
  3823    CONST.I        12                             
  3829    ACTION         ActionPlayAnimation            
  3834    JMP            12078                          
  3840    NOP                                           
  3842    CPTOPSP        -36, 4                         
  3850    CONST.S        "MID"                          
  3857    EQUAL.SS                                      
  3859    CPTOPSP        -4, 4                          
  3867    JZ             3887                           
  3873    CPTOPSP        -4, 4                          
  3881    JMP            3903                           
  3887    CPTOPSP        -40, 4                         
  3895    CONST.S        "MD"                           
  3901    EQUAL.SS                                      
  3903    LOGOR.II                                      
  3905    JZ             3982                           
  3911    CPTOPBP        -8, 4                          
  3919    CPDOWNSP       -56, 4                         
  3927    MOVSP          -4                             
  3933    CONST.I        2                              
  3939    CPDOWNSP       -104, 4                        
  3947    MOVSP          -4                             
  3953    CONST.F        4                              
  3959    CONST.F        1                              
  3965    CONST.I        13                             
  3971    ACTION         ActionPlayAnimation            
  3976    JMP            12078                          
  3982    NOP                                           
  3984    CPTOPSP        -36, 4                         
  3992    CONST.S        "MEDI"                         
  4000    EQUAL.SS                                      
  4002    CPTOPSP        -4, 4                          
  4010    JZ             4030                           
  4016    CPTOPSP        -4, 4                          
  4024    JMP            4046                           
  4030    CPTOPSP        -40, 4                         
  4038    CONST.S        "ME"                           
  4044    EQUAL.SS                                      
  4046    LOGOR.II                                      
  4048    JZ             4125                           
  4054    CPTOPBP        -4, 4                          
  4062    CPDOWNSP       -56, 4                         
  4070    MOVSP          -4                             
  4076    CONST.I        2                              
  4082    CPDOWNSP       -104, 4                        
  4090    MOVSP          -4                             
  4096    CONST.F        13                             
  4102    CONST.F        1                              
  4108    CONST.I        3                              
  4114    ACTION         ActionPlayAnimation            
  4119    JMP            12078                          
  4125    NOP                                           
  4127    CPTOPSP        -36, 4                         
  4135    CONST.S        "HEAL"                         
  4143    EQUAL.SS                                      
  4145    CPTOPSP        -4, 4                          
  4153    JZ             4173                           
  4159    CPTOPSP        -4, 4                          
  4167    JMP            4189                           
  4173    CPTOPSP        -40, 4                         
  4181    CONST.S        "HE"                           
  4187    EQUAL.SS                                      
  4189    LOGOR.II                                      
  4191    JZ             4251                           
  4197    CPTOPBP        -20, 4                         
  4205    CPDOWNSP       -56, 4                         
  4213    MOVSP          -4                             
  4219    CONST.I        3                              
  4225    CPDOWNSP       -104, 4                        
  4233    MOVSP          -4                             
  4239    JSR            31614                          
  4245    JMP            12078                          
  4251    NOP                                           
  4253    CPTOPSP        -36, 4                         
  4261    CONST.S        "BOW"                          
  4268    EQUAL.SS                                      
  4270    CPTOPSP        -4, 4                          
  4278    JZ             4298                           
  4284    CPTOPSP        -4, 4                          
  4292    JMP            4314                           
  4298    CPTOPSP        -40, 4                         
  4306    CONST.S        "BW"                           
  4312    EQUAL.SS                                      
  4314    LOGOR.II                                      
  4316    JZ             4393                           
  4322    CPTOPBP        -20, 4                         
  4330    CPDOWNSP       -56, 4                         
  4338    MOVSP          -4                             
  4344    CONST.I        1                              
  4350    CPDOWNSP       -104, 4                        
  4358    MOVSP          -4                             
  4364    CONST.F        4                              
  4370    CONST.F        1                              
  4376    CONST.I        105                            
  4382    ACTION         ActionPlayAnimation            
  4387    JMP            12078                          
  4393    NOP                                           
  4395    CPTOPSP        -36, 4                         
  4403    CONST.S        "GRET"                         
  4411    EQUAL.SS                                      
  4413    CPTOPSP        -4, 4                          
  4421    JZ             4441                           
  4427    CPTOPSP        -4, 4                          
  4435    JMP            4457                           
  4441    CPTOPSP        -40, 4                         
  4449    CONST.S        "GR"                           
  4455    EQUAL.SS                                      
  4457    LOGOR.II                                      
  4459    JZ             4536                           
  4465    CPTOPBP        -8, 4                          
  4473    CPDOWNSP       -56, 4                         
  4481    MOVSP          -4                             
  4487    CONST.I        1                              
  4493    CPDOWNSP       -104, 4                        
  4501    MOVSP          -4                             
  4507    CONST.F        4                              
  4513    CONST.F        1                              
  4519    CONST.I        107                            
  4525    ACTION         ActionPlayAnimation            
  4530    JMP            12078                          
  4536    NOP                                           
  4538    CPTOPSP        -36, 4                         
  4546    CONST.S        "TAUN"                         
  4554    EQUAL.SS                                      
  4556    CPTOPSP        -4, 4                          
  4564    JZ             4584                           
  4570    CPTOPSP        -4, 4                          
  4578    JMP            4600                           
  4584    CPTOPSP        -40, 4                         
  4592    CONST.S        "TU"                           
  4598    EQUAL.SS                                      
  4600    LOGOR.II                                      
  4602    JZ             4662                           
  4608    CPTOPBP        -20, 4                         
  4616    CPDOWNSP       -56, 4                         
  4624    MOVSP          -4                             
  4630    CONST.I        2                              
  4636    CPDOWNSP       -104, 4                        
  4644    MOVSP          -4                             
  4650    JSR            32001                          
  4656    JMP            12078                          
  4662    NOP                                           
  4664    CPTOPSP        -36, 4                         
  4672    CONST.S        "LIST"                         
  4680    EQUAL.SS                                      
  4682    CPTOPSP        -4, 4                          
  4690    JZ             4710                           
  4696    CPTOPSP        -4, 4                          
  4704    JMP            4726                           
  4710    CPTOPSP        -40, 4                         
  4718    CONST.S        "LI"                           
  4724    EQUAL.SS                                      
  4726    LOGOR.II                                      
  4728    JZ             4805                           
  4734    CPTOPBP        -8, 4                          
  4742    CPDOWNSP       -56, 4                         
  4750    MOVSP          -4                             
  4756    CONST.I        1                              
  4762    CPDOWNSP       -104, 4                        
  4770    MOVSP          -4                             
  4776    CONST.F        4                              
  4782    CONST.F        1                              
  4788    CONST.I        2                              
  4794    ACTION         ActionPlayAnimation            
  4799    JMP            12078                          
  4805    NOP                                           
  4807    CPTOPSP        -36, 4                         
  4815    CONST.S        "LOOK"                         
  4823    EQUAL.SS                                      
  4825    CPTOPSP        -4, 4                          
  4833    JZ             4853                           
  4839    CPTOPSP        -4, 4                          
  4847    JMP            4869                           
  4853    CPTOPSP        -40, 4                         
  4861    CONST.S        "LK"                           
  4867    EQUAL.SS                                      
  4869    LOGOR.II                                      
  4871    JZ             4948                           
  4877    CPTOPBP        -8, 4                          
  4885    CPDOWNSP       -56, 4                         
  4893    MOVSP          -4                             
  4899    CONST.I        1                              
  4905    CPDOWNSP       -104, 4                        
  4913    MOVSP          -4                             
  4919    CONST.F        4                              
  4925    CONST.F        1                              
  4931    CONST.I        5                              
  4937    ACTION         ActionPlayAnimation            
  4942    JMP            12078                          
  4948    NOP                                           
  4950    CPTOPSP        -36, 4                         
  4958    CONST.S        "DRUN"                         
  4966    EQUAL.SS                                      
  4968    CPTOPSP        -4, 4                          
  4976    JZ             4996                           
  4982    CPTOPSP        -4, 4                          
  4990    JMP            5012                           
  4996    CPTOPSP        -40, 4                         
  5004    CONST.S        "DK"                           
  5010    EQUAL.SS                                      
  5012    LOGOR.II                                      
  5014    JZ             5091                           
  5020    CPTOPBP        -20, 4                         
  5028    CPDOWNSP       -56, 4                         
  5036    MOVSP          -4                             
  5042    CONST.I        2                              
  5048    CPDOWNSP       -104, 4                        
  5056    MOVSP          -4                             
  5062    CONST.F        9                              
  5068    CONST.F        1                              
  5074    CONST.I        15                             
  5080    ACTION         ActionPlayAnimation            
  5085    JMP            12078                          
  5091    NOP                                           
  5093    CPTOPSP        -36, 4                         
  5101    CONST.S        "TIRD"                         
  5109    EQUAL.SS                                      
  5111    CPTOPSP        -4, 4                          
  5119    JZ             5139                           
  5125    CPTOPSP        -4, 4                          
  5133    JMP            5155                           
  5139    CPTOPSP        -40, 4                         
  5147    CONST.S        "TI"                           
  5153    EQUAL.SS                                      
  5155    LOGOR.II                                      
  5157    JZ             5234                           
  5163    CPTOPBP        -20, 4                         
  5171    CPDOWNSP       -56, 4                         
  5179    MOVSP          -4                             
  5185    CONST.I        2                              
  5191    CPDOWNSP       -104, 4                        
  5199    MOVSP          -4                             
  5205    CONST.F        9                              
  5211    CONST.F        1                              
  5217    CONST.I        14                             
  5223    ACTION         ActionPlayAnimation            
  5228    JMP            12078                          
  5234    NOP                                           
  5236    CPTOPSP        -36, 4                         
  5244    CONST.S        "MEAT"                         
  5252    EQUAL.SS                                      
  5254    CPTOPSP        -4, 4                          
  5262    JZ             5282                           
  5268    CPTOPSP        -4, 4                          
  5276    JMP            5298                           
  5282    CPTOPSP        -40, 4                         
  5290    CONST.S        "C1"                           
  5296    EQUAL.SS                                      
  5298    LOGOR.II                                      
  5300    JZ             5380                           
  5306    CPTOPBP        -20, 4                         
  5314    CPDOWNSP       -56, 4                         
  5322    MOVSP          -4                             
  5328    CONST.I        1                              
  5334    CPDOWNSP       -104, 4                        
  5342    MOVSP          -4                             
  5348    CONST.S        "nw_it_mmidmisc"..16           
  5368    JSR            32478                          
  5374    JMP            12078                          
  5380    NOP                                           
  5382    CPTOPSP        -36, 4                         
  5390    CONST.S        "FISH"                         
  5398    EQUAL.SS                                      
  5400    CPTOPSP        -4, 4                          
  5408    JZ             5428                           
  5414    CPTOPSP        -4, 4                          
  5422    JMP            5444                           
  5428    CPTOPSP        -40, 4                         
  5436    CONST.S        "C2"                           
  5442    EQUAL.SS                                      
  5444    LOGOR.II                                      
  5446    JZ             5526                           
  5452    CPTOPBP        -20, 4                         
  5460    CPDOWNSP       -56, 4                         
  5468    MOVSP          -4                             
  5474    CONST.I        1                              
  5480    CPDOWNSP       -104, 4                        
  5488    MOVSP          -4                             
  5494    CONST.S        "nw_it_msmlmisc"..16           
  5514    JSR            32478                          
  5520    JMP            12078                          
  5526    NOP                                           
  5528    CPTOPSP        -36, 4                         
  5536    CONST.S        "ALE"                          
  5543    EQUAL.SS                                      
  5545    CPTOPSP        -4, 4                          
  5553    JZ             5573                           
  5559    CPTOPSP        -4, 4                          
  5567    JMP            5589                           
  5573    CPTOPSP        -40, 4                         
  5581    CONST.S        "C3"                           
  5587    EQUAL.SS                                      
  5589    LOGOR.II                                      
  5591    JZ             5671                           
  5597    CPTOPBP        -20, 4                         
  5605    CPDOWNSP       -56, 4                         
  5613    MOVSP          -4                             
  5619    CONST.I        1                              
  5625    CPDOWNSP       -104, 4                        
  5633    MOVSP          -4                             
  5639    CONST.S        "nw_it_mpotion0"..16           
  5659    JSR            32478                          
  5665    JMP            12078                          
  5671    NOP                                           
  5673    CPTOPSP        -36, 4                         
  5681    CONST.S        "WINE"                         
  5689    EQUAL.SS                                      
  5691    CPTOPSP        -4, 4                          
  5699    JZ             5719                           
  5705    CPTOPSP        -4, 4                          
  5713    JMP            5735                           
  5719    CPTOPSP        -40, 4                         
  5727    CONST.S        "C4"                           
  5733    EQUAL.SS                                      
  5735    LOGOR.II                                      
  5737    JZ             5817                           
  5743    CPTOPBP        -20, 4                         
  5751    CPDOWNSP       -56, 4                         
  5759    MOVSP          -4                             
  5765    CONST.I        1                              
  5771    CPDOWNSP       -104, 4                        
  5779    MOVSP          -4                             
  5785    CONST.S        "nw_it_mpotion0"..16           
  5805    JSR            32478                          
  5811    JMP            12078                          
  5817    NOP                                           
  5819    CPTOPSP        -36, 4                         
  5827    CONST.S        "SPRT"                         
  5835    EQUAL.SS                                      
  5837    CPTOPSP        -4, 4                          
  5845    JZ             5865                           
  5851    CPTOPSP        -4, 4                          
  5859    JMP            5881                           
  5865    CPTOPSP        -40, 4                         
  5873    CONST.S        "C5"                           
  5879    EQUAL.SS                                      
  5881    LOGOR.II                                      
  5883    JZ             5963                           
  5889    CPTOPBP        -20, 4                         
  5897    CPDOWNSP       -56, 4                         
  5905    MOVSP          -4                             
  5911    CONST.I        1                              
  5917    CPDOWNSP       -104, 4                        
  5925    MOVSP          -4                             
  5931    CONST.S        "nw_it_mpotion0"..16           
  5951    JSR            32478                          
  5957    JMP            12078                          
  5963    NOP                                           
  5965    CPTOPSP        -36, 4                         
  5973    CONST.S        "EAT"                          
  5980    EQUAL.SS                                      
  5982    CPTOPSP        -4, 4                          
  5990    JZ             6010                           
  5996    CPTOPSP        -4, 4                          
  6004    JMP            6026                           
  6010    CPTOPSP        -40, 4                         
  6018    CONST.S        "EA"                           
  6024    EQUAL.SS                                      
  6026    LOGOR.II                                      
  6028    JZ             6088                           
  6034    CPTOPBP        -20, 4                         
  6042    CPDOWNSP       -56, 4                         
  6050    MOVSP          -4                             
  6056    CONST.I        2                              
  6062    CPDOWNSP       -104, 4                        
  6070    MOVSP          -4                             
  6076    JSR            32754                          
  6082    JMP            12078                          
  6088    NOP                                           
  6090    CPTOPSP        -36, 4                         
  6098    CONST.S        "RAND"                         
  6106    EQUAL.SS                                      
  6108    CPTOPSP        -4, 4                          
  6116    JZ             6136                           
  6122    CPTOPSP        -4, 4                          
  6130    JMP            6152                           
  6136    CPTOPSP        -40, 4                         
  6144    CONST.S        "RW"                           
  6150    EQUAL.SS                                      
  6152    LOGOR.II                                      
  6154    JZ             6214                           
  6160    CPTOPBP        -20, 4                         
  6168    CPDOWNSP       -56, 4                         
  6176    MOVSP          -4                             
  6182    CONST.I        3                              
  6188    CPDOWNSP       -104, 4                        
  6196    MOVSP          -4                             
  6202    JSR            32957                          
  6208    JMP            12078                          
  6214    NOP                                           
  6216    CONST.I        3                              
  6222    CPTOPSP        -40, 4                         
  6230    ACTION         GetStringLeft                  
  6235    CONST.S        "EFF"                          
  6242    EQUAL.SS                                      
  6244    JZ             6312                           
  6250    CPTOPBP        -8, 4                          
  6258    CPDOWNSP       -56, 4                         
  6266    MOVSP          -4                             
  6272    CONST.I        1                              
  6278    CPDOWNSP       -104, 4                        
  6286    MOVSP          -4                             
  6292    CPTOPSP        -36, 4                         
  6300    JSR            33395                          
  6306    JMP            12078                          
  6312    NOP                                           
  6314    CPTOPSP        -12, 4                         
  6322    CONST.S        "ANIM"                         
  6330    EQUAL.SS                                      
  6332    JZ             6508                           
  6338    CPTOPSP        -108, 68                       
  6346    JSR            20859                          
  6352    CPTOPSP        -36, 4                         
  6360    JSR            33815                          
  6366    RSADD.I                                       
  6368    RSADD.I                                       
  6370    RSADD.I                                       
  6372    RSADD.S                                       
  6374    RSADD.S                                       
  6376    RSADD.I                                       
  6378    RSADD.F                                       
  6380    RSADD.S                                       
  6382    RSADD.I                                       
  6384    RSADD.I                                       
  6386    RSADD.I                                       
  6388    RSADD.I                                       
  6390    RSADD.F                                       
  6392    RSADD.S                                       
  6394    RSADD.I                                       
  6396    RSADD.I                                       
  6398    RSADD.I                                       
  6400    JSR            19691                          
  6406    CPDOWNSP       -176, 68                       
  6414    MOVSP          -68                            
  6420    CPTOPSP        -108, 68                       
  6428    DESTRUCT       68, 8, 4                       
  6436    CONST.I        1                              
  6442    GT.II                                         
  6444    JZ             6478                           
  6450    CPTOPBP        -16, 4                         
  6458    CPDOWNSP       -56, 4                         
  6466    MOVSP          -4                             
  6472    JMP            6502                           
  6478    NOP                                           
  6480    CPTOPBP        -8, 4                          
  6488    CPDOWNSP       -56, 4                         
  6496    MOVSP          -4                             
  6502    JMP            12078                          
  6508    NOP                                           
  6510    CPTOPSP        -16, 4                         
  6518    CONST.S        "TT"                           
  6524    EQUAL.SS                                      
  6526    JZ             6594                           
  6532    CPTOPBP        -20, 4                         
  6540    CPDOWNSP       -56, 4                         
  6548    MOVSP          -4                             
  6554    CONST.I        2                              
  6560    CPDOWNSP       -104, 4                        
  6568    MOVSP          -4                             
  6574    CPTOPSP        -36, 4                         
  6582    JSR            36064                          
  6588    JMP            12078                          
  6594    NOP                                           
  6596    CPTOPSP        -12, 4                         
  6604    CONST.S        "FOTG"                         
  6612    EQUAL.SS                                      
  6614    CPTOPSP        -4, 4                          
  6622    JZ             6642                           
  6628    CPTOPSP        -4, 4                          
  6636    JMP            6658                           
  6642    CPTOPSP        -20, 4                         
  6650    CONST.S        "FT"                           
  6656    EQUAL.SS                                      
  6658    LOGOR.II                                      
  6660    JZ             6776                           
  6666    CPTOPBP        -20, 4                         
  6674    CPDOWNSP       -56, 4                         
  6682    MOVSP          -4                             
  6688    CPTOPSP        -108, 68                       
  6696    JSR            20859                          
  6702    CPTOPSP        -36, 4                         
  6710    JSR            36656                          
  6716    RSADD.I                                       
  6718    RSADD.I                                       
  6720    RSADD.I                                       
  6722    RSADD.S                                       
  6724    RSADD.S                                       
  6726    RSADD.I                                       
  6728    RSADD.F                                       
  6730    RSADD.S                                       
  6732    RSADD.I                                       
  6734    RSADD.I                                       
  6736    RSADD.I                                       
  6738    RSADD.I                                       
  6740    RSADD.F                                       
  6742    RSADD.S                                       
  6744    RSADD.I                                       
  6746    RSADD.I                                       
  6748    RSADD.I                                       
  6750    JSR            19691                          
  6756    CPDOWNSP       -176, 68                       
  6764    MOVSP          -68                            
  6770    JMP            12078                          
  6776    NOP                                           
  6778    CPTOPSP        -36, 4                         
  6786    CONST.S        "BULL"                         
  6794    EQUAL.SS                                      
  6796    CPTOPSP        -4, 4                          
  6804    JZ             6824                           
  6810    CPTOPSP        -4, 4                          
  6818    JMP            6840                           
  6824    CPTOPSP        -40, 4                         
  6832    CONST.S        "BU"                           
  6838    EQUAL.SS                                      
  6840    LOGOR.II                                      
  6842    JZ             6902                           
  6848    CPTOPBP        -20, 4                         
  6856    CPDOWNSP       -56, 4                         
  6864    MOVSP          -4                             
  6870    CONST.I        3                              
  6876    CPDOWNSP       -104, 4                        
  6884    MOVSP          -4                             
  6890    JSR            37157                          
  6896    JMP            12078                          
  6902    NOP                                           
  6904    CPTOPSP        -16, 4                         
  6912    CONST.S        "CP"                           
  6918    EQUAL.SS                                      
  6920    JZ             6988                           
  6926    CPTOPBP        -20, 4                         
  6934    CPDOWNSP       -56, 4                         
  6942    MOVSP          -4                             
  6948    CONST.I        3                              
  6954    CPDOWNSP       -104, 4                        
  6962    MOVSP          -4                             
  6968    CPTOPSP        -36, 4                         
  6976    JSR            37639                          
  6982    JMP            12078                          
  6988    NOP                                           
  6990    CPTOPSP        -16, 4                         
  6998    CONST.S        "AO"                           
  7004    EQUAL.SS                                      
  7006    JZ             7074                           
  7012    CPTOPBP        -20, 4                         
  7020    CPDOWNSP       -56, 4                         
  7028    MOVSP          -4                             
  7034    CONST.I        3                              
  7040    CPDOWNSP       -104, 4                        
  7048    MOVSP          -4                             
  7054    CPTOPSP        -36, 4                         
  7062    JSR            38328                          
  7068    JMP            12078                          
  7074    NOP                                           
  7076    CPTOPSP        -36, 4                         
  7084    CONST.S        "PROP"                         
  7092    EQUAL.SS                                      
  7094    CPTOPSP        -4, 4                          
  7102    JZ             7122                           
  7108    CPTOPSP        -4, 4                          
  7116    JMP            7138                           
  7122    CPTOPSP        -40, 4                         
  7130    CONST.S        "PR"                           
  7136    EQUAL.SS                                      
  7138    LOGOR.II                                      
  7140    JZ             7200                           
  7146    CPTOPBP        -20, 4                         
  7154    CPDOWNSP       -56, 4                         
  7162    MOVSP          -4                             
  7168    CONST.I        3                              
  7174    CPDOWNSP       -104, 4                        
  7182    MOVSP          -4                             
  7188    JSR            38574                          
  7194    JMP            12078                          
  7200    NOP                                           
  7202    CPTOPSP        -36, 4                         
  7210    CONST.S        "FOFM"                         
  7218    EQUAL.SS                                      
  7220    CPTOPSP        -4, 4                          
  7228    JZ             7248                           
  7234    CPTOPSP        -4, 4                          
  7242    JMP            7264                           
  7248    CPTOPSP        -40, 4                         
  7256    CONST.S        "FF"                           
  7262    EQUAL.SS                                      
  7264    LOGOR.II                                      
  7266    JZ             7332                           
  7272    CPTOPBP        -20, 4                         
  7280    CPDOWNSP       -56, 4                         
  7288    MOVSP          -4                             
  7294    CONST.I        5                              
  7300    CPDOWNSP       -104, 4                        
  7308    MOVSP          -4                             
  7314    CONST.I        0                              
  7320    JSR            39222                          
  7326    JMP            12078                          
  7332    NOP                                           
  7334    CPTOPSP        -36, 4                         
  7342    CONST.S        "FOMA"                         
  7350    EQUAL.SS                                      
  7352    CPTOPSP        -4, 4                          
  7360    JZ             7380                           
  7366    CPTOPSP        -4, 4                          
  7374    JMP            7396                           
  7380    CPTOPSP        -40, 4                         
  7388    CONST.S        "FM"                           
  7394    EQUAL.SS                                      
  7396    LOGOR.II                                      
  7398    JZ             7464                           
  7404    CPTOPBP        -20, 4                         
  7412    CPDOWNSP       -56, 4                         
  7420    MOVSP          -4                             
  7426    CONST.I        5                              
  7432    CPDOWNSP       -104, 4                        
  7440    MOVSP          -4                             
  7446    CONST.I        1                              
  7452    JSR            39222                          
  7458    JMP            12078                          
  7464    NOP                                           
  7466    CPTOPSP        -36, 4                         
  7474    CONST.S        "FOAN"                         
  7482    EQUAL.SS                                      
  7484    CPTOPSP        -4, 4                          
  7492    JZ             7512                           
  7498    CPTOPSP        -4, 4                          
  7506    JMP            7528                           
  7512    CPTOPSP        -40, 4                         
  7520    CONST.S        "FA"                           
  7526    EQUAL.SS                                      
  7528    LOGOR.II                                      
  7530    JZ             7596                           
  7536    CPTOPBP        -20, 4                         
  7544    CPDOWNSP       -56, 4                         
  7552    MOVSP          -4                             
  7558    CONST.I        5                              
  7564    CPDOWNSP       -104, 4                        
  7572    MOVSP          -4                             
  7578    CONST.I        2                              
  7584    JSR            39222                          
  7590    JMP            12078                          
  7596    NOP                                           
  7598    CPTOPSP        -36, 4                         
  7606    CONST.S        "FOPC"                         
  7614    EQUAL.SS                                      
  7616    CPTOPSP        -4, 4                          
  7624    JZ             7644                           
  7630    CPTOPSP        -4, 4                          
  7638    JMP            7660                           
  7644    CPTOPSP        -40, 4                         
  7652    CONST.S        "FP"                           
  7658    EQUAL.SS                                      
  7660    LOGOR.II                                      
  7662    JZ             7728                           
  7668    CPTOPBP        -20, 4                         
  7676    CPDOWNSP       -56, 4                         
  7684    MOVSP          -4                             
  7690    CONST.I        5                              
  7696    CPDOWNSP       -104, 4                        
  7704    MOVSP          -4                             
  7710    CONST.I        3                              
  7716    JSR            39222                          
  7722    JMP            12078                          
  7728    NOP                                           
  7730    CPTOPSP        -36, 4                         
  7738    CONST.S        "FOFP"                         
  7746    EQUAL.SS                                      
  7748    CPTOPSP        -4, 4                          
  7756    JZ             7776                           
  7762    CPTOPSP        -4, 4                          
  7770    JMP            7792                           
  7776    CPTOPSP        -40, 4                         
  7784    CONST.S        "Ff"                           
  7790    EQUAL.SS                                      
  7792    LOGOR.II                                      
  7794    JZ             7860                           
  7800    CPTOPBP        -20, 4                         
  7808    CPDOWNSP       -56, 4                         
  7816    MOVSP          -4                             
  7822    CONST.I        5                              
  7828    CPDOWNSP       -104, 4                        
  7836    MOVSP          -4                             
  7842    CONST.I        4                              
  7848    JSR            39222                          
  7854    JMP            12078                          
  7860    NOP                                           
  7862    CPTOPSP        -36, 4                         
  7870    CONST.S        "FOMP"                         
  7878    EQUAL.SS                                      
  7880    CPTOPSP        -4, 4                          
  7888    JZ             7908                           
  7894    CPTOPSP        -4, 4                          
  7902    JMP            7924                           
  7908    CPTOPSP        -40, 4                         
  7916    CONST.S        "Fm"                           
  7922    EQUAL.SS                                      
  7924    LOGOR.II                                      
  7926    JZ             7992                           
  7932    CPTOPBP        -20, 4                         
  7940    CPDOWNSP       -56, 4                         
  7948    MOVSP          -4                             
  7954    CONST.I        5                              
  7960    CPDOWNSP       -104, 4                        
  7968    MOVSP          -4                             
  7974    CONST.I        5                              
  7980    JSR            39222                          
  7986    JMP            12078                          
  7992    NOP                                           
  7994    CPTOPSP        -36, 4                         
  8002    CONST.S        "WORS"                         
  8010    EQUAL.SS                                      
  8012    CPTOPSP        -4, 4                          
  8020    JZ             8040                           
  8026    CPTOPSP        -4, 4                          
  8034    JMP            8056                           
  8040    CPTOPSP        -40, 4                         
  8048    CONST.S        "WS"                           
  8054    EQUAL.SS                                      
  8056    LOGOR.II                                      
  8058    JZ             8135                           
  8064    CPTOPBP        -20, 4                         
  8072    CPDOWNSP       -56, 4                         
  8080    MOVSP          -4                             
  8086    CONST.I        2                              
  8092    CPDOWNSP       -104, 4                        
  8100    MOVSP          -4                             
  8106    CONST.F        9                              
  8112    CONST.F        1                              
  8118    CONST.I        4                              
  8124    ACTION         ActionPlayAnimation            
  8129    JMP            12078                          
  8135    NOP                                           
  8137    CPTOPSP        -36, 4                         
  8145    CONST.S        "WOPC"                         
  8153    EQUAL.SS                                      
  8155    CPTOPSP        -4, 4                          
  8163    JZ             8183                           
  8169    CPTOPSP        -4, 4                          
  8177    JMP            8199                           
  8183    CPTOPSP        -40, 4                         
  8191    CONST.S        "WO"                           
  8197    EQUAL.SS                                      
  8199    LOGOR.II                                      
  8201    JZ             8267                           
  8207    CPTOPBP        -8, 4                          
  8215    CPDOWNSP       -56, 4                         
  8223    MOVSP          -4                             
  8229    CONST.I        3                              
  8235    CPDOWNSP       -104, 4                        
  8243    MOVSP          -4                             
  8249    CONST.I        0                              
  8255    JSR            40033                          
  8261    JMP            12078                          
  8267    NOP                                           
  8269    CPTOPSP        -36, 4                         
  8277    CONST.S        "WOCR"                         
  8285    EQUAL.SS                                      
  8287    CPTOPSP        -4, 4                          
  8295    JZ             8315                           
  8301    CPTOPSP        -4, 4                          
  8309    JMP            8331                           
  8315    CPTOPSP        -40, 4                         
  8323    CONST.S        "WC"                           
  8329    EQUAL.SS                                      
  8331    LOGOR.II                                      
  8333    JZ             8399                           
  8339    CPTOPBP        -8, 4                          
  8347    CPDOWNSP       -56, 4                         
  8355    MOVSP          -4                             
  8361    CONST.I        3                              
  8367    CPDOWNSP       -104, 4                        
  8375    MOVSP          -4                             
  8381    CONST.I        1                              
  8387    JSR            40033                          
  8393    JMP            12078                          
  8399    NOP                                           
  8401    CPTOPSP        -36, 4                         
  8409    CONST.S        "ATTK"                         
  8417    EQUAL.SS                                      
  8419    CPTOPSP        -4, 4                          
  8427    JZ             8447                           
  8433    CPTOPSP        -4, 4                          
  8441    JMP            8463                           
  8447    CPTOPSP        -40, 4                         
  8455    CONST.S        "AT"                           
  8461    EQUAL.SS                                      
  8463    LOGOR.II                                      
  8465    JZ             8525                           
  8471    CPTOPBP        -20, 4                         
  8479    CPDOWNSP       -56, 4                         
  8487    MOVSP          -4                             
  8493    CONST.I        2                              
  8499    CPDOWNSP       -104, 4                        
  8507    MOVSP          -4                             
  8513    JSR            40582                          
  8519    JMP            12078                          
  8525    NOP                                           
  8527    CPTOPSP        -36, 4                         
  8535    CONST.S        "LTON"                         
  8543    EQUAL.SS                                      
  8545    CPTOPSP        -4, 4                          
  8553    JZ             8573                           
  8559    CPTOPSP        -4, 4                          
  8567    JMP            8589                           
  8573    CPTOPSP        -40, 4                         
  8581    CONST.S        "LO"                           
  8587    EQUAL.SS                                      
  8589    LOGOR.II                                      
  8591    JZ             8657                           
  8597    CPTOPBP        -20, 4                         
  8605    CPDOWNSP       -56, 4                         
  8613    MOVSP          -4                             
  8619    CONST.I        2                              
  8625    CPDOWNSP       -104, 4                        
  8633    MOVSP          -4                             
  8639    CONST.I        0                              
  8645    JSR            40779                          
  8651    JMP            12078                          
  8657    NOP                                           
  8659    CPTOPSP        -36, 4                         
  8667    CONST.S        "LTOF"                         
  8675    EQUAL.SS                                      
  8677    CPTOPSP        -4, 4                          
  8685    JZ             8705                           
  8691    CPTOPSP        -4, 4                          
  8699    JMP            8721                           
  8705    CPTOPSP        -40, 4                         
  8713    CONST.S        "Lo"                           
  8719    EQUAL.SS                                      
  8721    LOGOR.II                                      
  8723    JZ             8789                           
  8729    CPTOPBP        -20, 4                         
  8737    CPDOWNSP       -56, 4                         
  8745    MOVSP          -4                             
  8751    CONST.I        2                              
  8757    CPDOWNSP       -104, 4                        
  8765    MOVSP          -4                             
  8771    CONST.I        1                              
  8777    JSR            40779                          
  8783    JMP            12078                          
  8789    NOP                                           
  8791    CONST.I        3                              
  8797    CPTOPSP        -40, 4                         
  8805    ACTION         GetStringLeft                  
  8810    CONST.S        "MAG"                          
  8817    EQUAL.SS                                      
  8819    CPTOPSP        -4, 4                          
  8827    JZ             8847                           
  8833    CPTOPSP        -4, 4                          
  8841    JMP            8899                           
  8847    CPTOPSP        -24, 4                         
  8855    CONST.S        "M"                            
  8860    EQUAL.SS                                      
  8862    CPTOPSP        -4, 4                          
  8870    JZ             8899                           
  8876    CPTOPSP        -44, 4                         
  8884    ACTION         GetStringLength                
  8889    CONST.I        2                              
  8895    EQUAL.II                                      
  8897    LOGAND.II                                     
  8899    LOGOR.II                                      
  8901    JZ             8993                           
  8907    CPTOPBP        -8, 4                          
  8915    CPDOWNSP       -56, 4                         
  8923    MOVSP          -4                             
  8929    CONST.I        1                              
  8935    CPDOWNSP       -104, 4                        
  8943    MOVSP          -4                             
  8949    CONST.I        1                              
  8955    CPTOPSP        -40, 4                         
  8963    ACTION         GetStringRight                 
  8968    ACTION         StringToInt                    
  8973    CONST.I        1                              
  8979    SUB.II                                        
  8981    JSR            41379                          
  8987    JMP            12078                          
  8993    NOP                                           
  8995    CPTOPSP        -36, 4                         
  9003    CONST.S        "KILL"                         
  9011    EQUAL.SS                                      
  9013    CPTOPSP        -4, 4                          
  9021    JZ             9041                           
  9027    CPTOPSP        -4, 4                          
  9035    JMP            9057                           
  9041    CPTOPSP        -40, 4                         
  9049    CONST.S        "KI"                           
  9055    EQUAL.SS                                      
  9057    LOGOR.II                                      
  9059    JZ             9119                           
  9065    CPTOPBP        -20, 4                         
  9073    CPDOWNSP       -56, 4                         
  9081    MOVSP          -4                             
  9087    CONST.I        3                              
  9093    CPDOWNSP       -104, 4                        
  9101    MOVSP          -4                             
  9107    JSR            41601                          
  9113    JMP            12078                          
  9119    NOP                                           
  9121    CONST.I        5                              
  9127    CPTOPSP        -40, 4                         
  9135    ACTION         GetStringLeft                  
  9140    CONST.S        "LYRIC"                        
  9149    EQUAL.SS                                      
  9151    CPTOPSP        -4, 4                          
  9159    JZ             9179                           
  9165    CPTOPSP        -4, 4                          
  9173    JMP            9195                           
  9179    CPTOPSP        -20, 4                         
  9187    CONST.S        "LY"                           
  9193    EQUAL.SS                                      
  9195    LOGOR.II                                      
  9197    JZ             9333                           
  9203    CPTOPBP        -16, 4                         
  9211    CPDOWNSP       -56, 4                         
  9219    MOVSP          -4                             
  9225    CONST.I        4                              
  9231    CPDOWNSP       -104, 4                        
  9239    MOVSP          -4                             
  9245    CPTOPSP        -108, 68                       
  9253    JSR            20859                          
  9259    CPTOPSP        -36, 4                         
  9267    JSR            42031                          
  9273    RSADD.I                                       
  9275    RSADD.I                                       
  9277    RSADD.I                                       
  9279    RSADD.S                                       
  9281    RSADD.S                                       
  9283    RSADD.I                                       
  9285    RSADD.F                                       
  9287    RSADD.S                                       
  9289    RSADD.I                                       
  9291    RSADD.I                                       
  9293    RSADD.I                                       
  9295    RSADD.I                                       
  9297    RSADD.F                                       
  9299    RSADD.S                                       
  9301    RSADD.I                                       
  9303    RSADD.I                                       
  9305    RSADD.I                                       
  9307    JSR            19691                          
  9313    CPDOWNSP       -176, 68                       
  9321    MOVSP          -68                            
  9327    JMP            12078                          
  9333    NOP                                           
  9335    CPTOPSP        -36, 4                         
  9343    CONST.S        "DIE"                          
  9350    EQUAL.SS                                      
  9352    CPTOPSP        -4, 4                          
  9360    JZ             9380                           
  9366    CPTOPSP        -4, 4                          
  9374    JMP            9396                           
  9380    CPTOPSP        -40, 4                         
  9388    CONST.S        "DI"                           
  9394    EQUAL.SS                                      
  9396    LOGOR.II                                      
  9398    JZ             9514                           
  9404    CPTOPBP        -8, 4                          
  9412    CPDOWNSP       -56, 4                         
  9420    MOVSP          -4                             
  9426    CONST.I        1                              
  9432    CPDOWNSP       -104, 4                        
  9440    MOVSP          -4                             
  9446    CONST.I        1                              
  9452    CONST.I        1                              
  9458    ACTION         EffectDeath                    
  9463    CPDOWNSP       -28, 4                         
  9471    MOVSP          -4                             
  9477    CONST.F        200                            
  9483    CONST.O        0x00000000                     
  9489    CPTOPSP        -32, 4                         
  9497    CONST.I        2                              
  9503    ACTION         ApplyEffectToObject            
  9508    JMP            12078                          
  9514    NOP                                           
  9516    CPTOPSP        -36, 4                         
  9524    CONST.S        "DISA"                         
  9532    EQUAL.SS                                      
  9534    CPTOPSP        -4, 4                          
  9542    JZ             9562                           
  9548    CPTOPSP        -4, 4                          
  9556    JMP            9578                           
  9562    CPTOPSP        -40, 4                         
  9570    CONST.S        "DS"                           
  9576    EQUAL.SS                                      
  9578    LOGOR.II                                      
  9580    JZ             9690                           
  9586    CPTOPBP        -20, 4                         
  9594    CPDOWNSP       -56, 4                         
  9602    MOVSP          -4                             
  9608    CONST.I        1                              
  9614    CPDOWNSP       -104, 4                        
  9622    MOVSP          -4                             
  9628    CONST.I        1                              
  9634    ACTION         EffectDisappear                
  9639    CPDOWNSP       -28, 4                         
  9647    MOVSP          -4                             
  9653    CONST.F        6                              
  9659    CONST.O        0x00000000                     
  9665    CPTOPSP        -32, 4                         
  9673    CONST.I        2                              
  9679    ACTION         ApplyEffectToObject            
  9684    JMP            12078                          
  9690    NOP                                           
  9692    CPTOPSP        -36, 4                         
  9700    CONST.S        "REAP"                         
  9708    EQUAL.SS                                      
  9710    CPTOPSP        -4, 4                          
  9718    JZ             9738                           
  9724    CPTOPSP        -4, 4                          
  9732    JMP            9754                           
  9738    CPTOPSP        -40, 4                         
  9746    CONST.S        "Ra"                           
  9752    EQUAL.SS                                      
  9754    LOGOR.II                                      
  9756    JZ             9866                           
  9762    CPTOPBP        -20, 4                         
  9770    CPDOWNSP       -56, 4                         
  9778    MOVSP          -4                             
  9784    CONST.I        1                              
  9790    CPDOWNSP       -104, 4                        
  9798    MOVSP          -4                             
  9804    CONST.I        1                              
  9810    ACTION         EffectAppear                   
  9815    CPDOWNSP       -28, 4                         
  9823    MOVSP          -4                             
  9829    CONST.F        6                              
  9835    CONST.O        0x00000000                     
  9841    CPTOPSP        -32, 4                         
  9849    CONST.I        2                              
  9855    ACTION         ApplyEffectToObject            
  9860    JMP            12078                          
  9866    NOP                                           
  9868    CPTOPSP        -36, 4                         
  9876    CONST.S        "TURN"                         
  9884    EQUAL.SS                                      
  9886    CPTOPSP        -4, 4                          
  9894    JZ             9914                           
  9900    CPTOPSP        -4, 4                          
  9908    JMP            9930                           
  9914    CPTOPSP        -40, 4                         
  9922    CONST.S        "TR"                           
  9928    EQUAL.SS                                      
  9930    LOGOR.II                                      
  9932    JZ             9992                           
  9938    CPTOPBP        -20, 4                         
  9946    CPDOWNSP       -56, 4                         
  9954    MOVSP          -4                             
  9960    CONST.I        3                              
  9966    CPDOWNSP       -104, 4                        
  9974    MOVSP          -4                             
  9980    JSR            43189                          
  9986    JMP            12078                          
  9992    NOP                                           
  9994    CPTOPSP        -36, 4                         
  10002   CONST.S        "SCRT"                         
  10010   EQUAL.SS                                      
  10012   CPTOPSP        -4, 4                          
  10020   JZ             10040                          
  10026   CPTOPSP        -4, 4                          
  10034   JMP            10056                          
  10040   CPTOPSP        -40, 4                         
  10048   CONST.S        "SH"                           
  10054   EQUAL.SS                                      
  10056   LOGOR.II                                      
  10058   JZ             10135                          
  10064   CPTOPBP        -8, 4                          
  10072   CPDOWNSP       -56, 4                         
  10080   MOVSP          -4                             
  10086   CONST.I        1                              
  10092   CPDOWNSP       -104, 4                        
  10100   MOVSP          -4                             
  10106   CONST.F        4                              
  10112   CONST.F        1                              
  10118   CONST.I        102                            
  10124   ACTION         ActionPlayAnimation            
  10129   JMP            12078                          
  10135   NOP                                           
  10137   CPTOPSP        -36, 4                         
  10145   CONST.S        "BORD"                         
  10153   EQUAL.SS                                      
  10155   CPTOPSP        -4, 4                          
  10163   JZ             10183                          
  10169   CPTOPSP        -4, 4                          
  10177   JMP            10199                          
  10183   CPTOPSP        -40, 4                         
  10191   CONST.S        "BO"                           
  10197   EQUAL.SS                                      
  10199   LOGOR.II                                      
  10201   JZ             10278                          
  10207   CPTOPBP        -12, 4                         
  10215   CPDOWNSP       -56, 4                         
  10223   MOVSP          -4                             
  10229   CONST.I        1                              
  10235   CPDOWNSP       -104, 4                        
  10243   MOVSP          -4                             
  10249   CONST.F        4                              
  10255   CONST.F        1                              
  10261   CONST.I        103                            
  10267   ACTION         ActionPlayAnimation            
  10272   JMP            12078                          
  10278   NOP                                           
  10280   CONST.I        3                              
  10286   CPTOPSP        -40, 4                         
  10294   ACTION         GetStringLeft                  
  10299   CONST.S        "RNS"                          
  10306   EQUAL.SS                                      
  10308   CPTOPSP        -4, 4                          
  10316   JZ             10336                          
  10322   CPTOPSP        -4, 4                          
  10330   JMP            10388                          
  10336   CPTOPSP        -24, 4                         
  10344   CONST.S        "R"                            
  10349   EQUAL.SS                                      
  10351   CPTOPSP        -4, 4                          
  10359   JZ             10388                          
  10365   CPTOPSP        -44, 4                         
  10373   ACTION         GetStringLength                
  10378   CONST.I        2                              
  10384   EQUAL.II                                      
  10386   LOGAND.II                                     
  10388   LOGOR.II                                      
  10390   JZ             10534                          
  10396   CPTOPBP        -8, 4                          
  10404   CPDOWNSP       -56, 4                         
  10412   MOVSP          -4                             
  10418   CONST.I        1                              
  10424   CPDOWNSP       -104, 4                        
  10432   MOVSP          -4                             
  10438   CONST.I        1                              
  10444   CPTOPSP        -40, 4                         
  10452   ACTION         GetStringRight                 
  10457   CONST.S        "0"                            
  10462   EQUAL.SS                                      
  10464   JZ             10488                          
  10470   CONST.I        9                              
  10476   JSR            43791                          
  10482   JMP            10528                          
  10488   NOP                                           
  10490   CONST.I        1                              
  10496   CPTOPSP        -40, 4                         
  10504   ACTION         GetStringRight                 
  10509   ACTION         StringToInt                    
  10514   CONST.I        1                              
  10520   SUB.II                                        
  10522   JSR            43791                          
  10528   JMP            12078                          
  10534   NOP                                           
  10536   CPTOPSP        -36, 4                         
  10544   CONST.S        "VIC1"                         
  10552   EQUAL.SS                                      
  10554   CPTOPSP        -4, 4                          
  10562   JZ             10582                          
  10568   CPTOPSP        -4, 4                          
  10576   JMP            10598                          
  10582   CPTOPSP        -40, 4                         
  10590   CONST.S        "V1"                           
  10596   EQUAL.SS                                      
  10598   LOGOR.II                                      
  10600   JZ             10677                          
  10606   CPTOPBP        -8, 4                          
  10614   CPDOWNSP       -56, 4                         
  10622   MOVSP          -4                             
  10628   CONST.I        1                              
  10634   CPDOWNSP       -104, 4                        
  10642   MOVSP          -4                             
  10648   CONST.F        3                              
  10654   CONST.F        1                              
  10660   CONST.I        109                            
  10666   ACTION         ActionPlayAnimation            
  10671   JMP            12078                          
  10677   NOP                                           
  10679   CPTOPSP        -36, 4                         
  10687   CONST.S        "VIC2"                         
  10695   EQUAL.SS                                      
  10697   CPTOPSP        -4, 4                          
  10705   JZ             10725                          
  10711   CPTOPSP        -4, 4                          
  10719   JMP            10741                          
  10725   CPTOPSP        -40, 4                         
  10733   CONST.S        "V2"                           
  10739   EQUAL.SS                                      
  10741   LOGOR.II                                      
  10743   JZ             10820                          
  10749   CPTOPBP        -8, 4                          
  10757   CPDOWNSP       -56, 4                         
  10765   MOVSP          -4                             
  10771   CONST.I        1                              
  10777   CPDOWNSP       -104, 4                        
  10785   MOVSP          -4                             
  10791   CONST.F        3                              
  10797   CONST.F        1                              
  10803   CONST.I        110                            
  10809   ACTION         ActionPlayAnimation            
  10814   JMP            12078                          
  10820   NOP                                           
  10822   CPTOPSP        -36, 4                         
  10830   CONST.S        "VIC3"                         
  10838   EQUAL.SS                                      
  10840   CPTOPSP        -4, 4                          
  10848   JZ             10868                          
  10854   CPTOPSP        -4, 4                          
  10862   JMP            10884                          
  10868   CPTOPSP        -40, 4                         
  10876   CONST.S        "V3"                           
  10882   EQUAL.SS                                      
  10884   LOGOR.II                                      
  10886   JZ             10963                          
  10892   CPTOPBP        -8, 4                          
  10900   CPDOWNSP       -56, 4                         
  10908   MOVSP          -4                             
  10914   CONST.I        1                              
  10920   CPDOWNSP       -104, 4                        
  10928   MOVSP          -4                             
  10934   CONST.F        3                              
  10940   CONST.F        1                              
  10946   CONST.I        111                            
  10952   ACTION         ActionPlayAnimation            
  10957   JMP            12078                          
  10963   NOP                                           
  10965   CPTOPSP        -36, 4                         
  10973   CONST.S        "PAU1"                         
  10981   EQUAL.SS                                      
  10983   CPTOPSP        -4, 4                          
  10991   JZ             11011                          
  10997   CPTOPSP        -4, 4                          
  11005   JMP            11027                          
  11011   CPTOPSP        -40, 4                         
  11019   CONST.S        "P1"                           
  11025   EQUAL.SS                                      
  11027   LOGOR.II                                      
  11029   JZ             11106                          
  11035   CPTOPBP        -20, 4                         
  11043   CPDOWNSP       -56, 4                         
  11051   MOVSP          -4                             
  11057   CONST.I        1                              
  11063   CPDOWNSP       -104, 4                        
  11071   MOVSP          -4                             
  11077   CONST.F        3                              
  11083   CONST.F        1                              
  11089   CONST.I        0                              
  11095   ACTION         ActionPlayAnimation            
  11100   JMP            12078                          
  11106   NOP                                           
  11108   CPTOPSP        -36, 4                         
  11116   CONST.S        "PAU2"                         
  11124   EQUAL.SS                                      
  11126   CPTOPSP        -4, 4                          
  11134   JZ             11154                          
  11140   CPTOPSP        -4, 4                          
  11148   JMP            11170                          
  11154   CPTOPSP        -40, 4                         
  11162   CONST.S        "P2"                           
  11168   EQUAL.SS                                      
  11170   LOGOR.II                                      
  11172   JZ             11249                          
  11178   CPTOPBP        -20, 4                         
  11186   CPDOWNSP       -56, 4                         
  11194   MOVSP          -4                             
  11200   CONST.I        1                              
  11206   CPDOWNSP       -104, 4                        
  11214   MOVSP          -4                             
  11220   CONST.F        3                              
  11226   CONST.F        1                              
  11232   CONST.I        1                              
  11238   ACTION         ActionPlayAnimation            
  11243   JMP            12078                          
  11249   NOP                                           
  11251   CPTOPSP        -36, 4                         
  11259   CONST.S        "POIS"                         
  11267   EQUAL.SS                                      
  11269   CPTOPSP        -4, 4                          
  11277   JZ             11297                          
  11283   CPTOPSP        -4, 4                          
  11291   JMP            11313                          
  11297   CPTOPSP        -40, 4                         
  11305   CONST.S        "PO"                           
  11311   EQUAL.SS                                      
  11313   LOGOR.II                                      
  11315   JZ             11448                          
  11321   CPTOPBP        -8, 4                          
  11329   CPDOWNSP       -56, 4                         
  11337   MOVSP          -4                             
  11343   CONST.I        1                              
  11349   CPDOWNSP       -104, 4                        
  11357   MOVSP          -4                             
  11363   CONST.I        34                             
  11369   ACTION         EffectPoison                   
  11374   CPDOWNSP       -28, 4                         
  11382   MOVSP          -4                             
  11388   STORESTATE.E0  60, 108                        
  11398   JMP            11437                          
  11404   CONST.F        30                             
  11410   CONST.O        0x00000000                     
  11416   CPTOPSP        -32, 4                         
  11424   CONST.I        1                              
  11430   ACTION         ApplyEffectToObject            
  11435   RET                                           
  11437   ACTION         ActionDoCommand                
  11442   JMP            12078                          
  11448   NOP                                           
  11450   CPTOPSP        -36, 4                         
  11458   CONST.S        "HELT"                         
  11466   EQUAL.SS                                      
  11468   CPTOPSP        -4, 4                          
  11476   JZ             11496                          
  11482   CPTOPSP        -4, 4                          
  11490   JMP            11512                          
  11496   CPTOPSP        -40, 4                         
  11504   CONST.S        "HS"                           
  11510   EQUAL.SS                                      
  11512   LOGOR.II                                      
  11514   JZ             11574                          
  11520   CPTOPBP        -8, 4                          
  11528   CPDOWNSP       -56, 4                         
  11536   MOVSP          -4                             
  11542   CONST.I        1                              
  11548   CPDOWNSP       -104, 4                        
  11556   MOVSP          -4                             
  11562   JSR            52218                          
  11568   JMP            12078                          
  11574   NOP                                           
  11576   CPTOPSP        -36, 4                         
  11584   CONST.S        "STTR"                         
  11592   EQUAL.SS                                      
  11594   CPTOPSP        -4, 4                          
  11602   JZ             11622                          
  11608   CPTOPSP        -4, 4                          
  11616   JMP            11638                          
  11622   CPTOPSP        -40, 4                         
  11630   CONST.S        "ST"                           
  11636   EQUAL.SS                                      
  11638   LOGOR.II                                      
  11640   JZ             11700                          
  11646   CPTOPBP        -20, 4                         
  11654   CPDOWNSP       -56, 4                         
  11662   MOVSP          -4                             
  11668   CONST.I        2                              
  11674   CPDOWNSP       -104, 4                        
  11682   MOVSP          -4                             
  11688   JSR            52338                          
  11694   JMP            12078                          
  11700   NOP                                           
  11702   CPTOPSP        -36, 4                         
  11710   CONST.S        "RMTR"                         
  11718   EQUAL.SS                                      
  11720   CPTOPSP        -4, 4                          
  11728   JZ             11748                          
  11734   CPTOPSP        -4, 4                          
  11742   JMP            11764                          
  11748   CPTOPSP        -40, 4                         
  11756   CONST.S        "RT"                           
  11762   EQUAL.SS                                      
  11764   LOGOR.II                                      
  11766   JZ             11826                          
  11772   CPTOPBP        -20, 4                         
  11780   CPDOWNSP       -56, 4                         
  11788   MOVSP          -4                             
  11794   CONST.I        2                              
  11800   CPDOWNSP       -104, 4                        
  11808   MOVSP          -4                             
  11814   JSR            55109                          
  11820   JMP            12078                          
  11826   NOP                                           
  11828   CPTOPSP        -36, 4                         
  11836   CONST.S        "PKLK"                         
  11844   EQUAL.SS                                      
  11846   CPTOPSP        -4, 4                          
  11854   JZ             11874                          
  11860   CPTOPSP        -4, 4                          
  11868   JMP            11890                          
  11874   CPTOPSP        -40, 4                         
  11882   CONST.S        "PK"                           
  11888   EQUAL.SS                                      
  11890   LOGOR.II                                      
  11892   JZ             11952                          
  11898   CPTOPBP        -20, 4                         
  11906   CPDOWNSP       -56, 4                         
  11914   MOVSP          -4                             
  11920   CONST.I        2                              
  11926   CPDOWNSP       -104, 4                        
  11934   MOVSP          -4                             
  11940   JSR            56004                          
  11946   JMP            12078                          
  11952   NOP                                           
  11954   CPTOPSP        -36, 4                         
  11962   CONST.S        "KNOC"                         
  11970   EQUAL.SS                                      
  11972   CPTOPSP        -4, 4                          
  11980   JZ             12000                          
  11986   CPTOPSP        -4, 4                          
  11994   JMP            12016                          
  12000   CPTOPSP        -40, 4                         
  12008   CONST.S        "KN"                           
  12014   EQUAL.SS                                      
  12016   LOGOR.II                                      
  12018   JZ             12078                          
  12024   CPTOPBP        -20, 4                         
  12032   CPDOWNSP       -56, 4                         
  12040   MOVSP          -4                             
  12046   CONST.I        2                              
  12052   CPDOWNSP       -104, 4                        
  12060   MOVSP          -4                             
  12066   JSR            56832                          
  12072   JMP            12078                          
  12078   CONST.I        3                              
  12084   CPTOPSP        -40, 4                         
  12092   ACTION         GetStringLeft                  
  12097   CONST.S        "SNG"                          
  12104   EQUAL.SS                                      
  12106   CPTOPSP        -4, 4                          
  12114   JZ             12134                          
  12120   CPTOPSP        -4, 4                          
  12128   JMP            12186                          
  12134   CPTOPSP        -24, 4                         
  12142   CONST.S        "r"                            
  12147   EQUAL.SS                                      
  12149   CPTOPSP        -4, 4                          
  12157   JZ             12186                          
  12163   CPTOPSP        -44, 4                         
  12171   ACTION         GetStringLength                
  12176   CONST.I        2                              
  12182   EQUAL.II                                      
  12184   LOGAND.II                                     
  12186   LOGOR.II                                      
  12188   JZ             12280                          
  12194   CPTOPBP        -16, 4                         
  12202   CPDOWNSP       -56, 4                         
  12210   MOVSP          -4                             
  12216   CONST.I        12                             
  12222   CPDOWNSP       -104, 4                        
  12230   MOVSP          -4                             
  12236   CONST.I        1                              
  12242   CPTOPSP        -40, 4                         
  12250   ACTION         GetStringRight                 
  12255   ACTION         StringToInt                    
  12260   CONST.I        1                              
  12266   SUB.II                                        
  12268   JSR            57640                          
  12274   JMP            19669                          
  12280   NOP                                           
  12282   CPTOPSP        -36, 4                         
  12290   CONST.S        "CLAC"                         
  12298   EQUAL.SS                                      
  12300   CPTOPSP        -4, 4                          
  12308   JZ             12328                          
  12314   CPTOPSP        -4, 4                          
  12322   JMP            12344                          
  12328   CPTOPSP        -40, 4                         
  12336   CONST.S        "ca"                           
  12342   EQUAL.SS                                      
  12344   LOGOR.II                                      
  12346   JZ             12440                          
  12352   CPTOPBP        -8, 4                          
  12360   CPDOWNSP       -56, 4                         
  12368   MOVSP          -4                             
  12374   CONST.I        1                              
  12380   CPDOWNSP       -104, 4                        
  12388   MOVSP          -4                             
  12394   STORESTATE.E0  60, 108                        
  12404   JMP            12423                          
  12410   CONST.I        0                              
  12416   ACTION         ClearAllActions                
  12421   RET                                           
  12423   CONST.O        0x00000000                     
  12429   ACTION         AssignCommand                  
  12434   JMP            19669                          
  12440   NOP                                           
  12442   CPTOPSP        -36, 4                         
  12450   CONST.S        "WAKE"                         
  12458   EQUAL.SS                                      
  12460   CPTOPSP        -4, 4                          
  12468   JZ             12488                          
  12474   CPTOPSP        -4, 4                          
  12482   JMP            12504                          
  12488   CPTOPSP        -40, 4                         
  12496   CONST.S        "WK"                           
  12502   EQUAL.SS                                      
  12504   LOGOR.II                                      
  12506   JZ             12566                          
  12512   CPTOPBP        -20, 4                         
  12520   CPDOWNSP       -56, 4                         
  12528   MOVSP          -4                             
  12534   CONST.I        2                              
  12540   CPDOWNSP       -104, 4                        
  12548   MOVSP          -4                             
  12554   JSR            62058                          
  12560   JMP            19669                          
  12566   NOP                                           
  12568   CPTOPSP        -36, 4                         
  12576   CONST.S        "HELP"                         
  12584   EQUAL.SS                                      
  12586   CPTOPSP        -4, 4                          
  12594   JZ             12614                          
  12600   CPTOPSP        -4, 4                          
  12608   JMP            12630                          
  12614   CPTOPSP        -40, 4                         
  12622   CONST.S        "HP"                           
  12628   EQUAL.SS                                      
  12630   LOGOR.II                                      
  12632   JZ             12686                          
  12638   CPTOPBP        -20, 4                         
  12646   CPDOWNSP       -56, 4                         
  12654   MOVSP          -4                             
  12660   CONST.I        1                              
  12666   CPDOWNSP       -104, 4                        
  12674   MOVSP          -4                             
  12680   JMP            19669                          
  12686   NOP                                           
  12688   CPTOPSP        -36, 4                         
  12696   CONST.S        "CAMP"                         
  12704   EQUAL.SS                                      
  12706   CPTOPSP        -4, 4                          
  12714   JZ             12734                          
  12720   CPTOPSP        -4, 4                          
  12728   JMP            12750                          
  12734   CPTOPSP        -40, 4                         
  12742   CONST.S        "CF"                           
  12748   EQUAL.SS                                      
  12750   LOGOR.II                                      
  12752   JZ             12812                          
  12758   CPTOPBP        -20, 4                         
  12766   CPDOWNSP       -56, 4                         
  12774   MOVSP          -4                             
  12780   CONST.I        1                              
  12786   CPDOWNSP       -104, 4                        
  12794   MOVSP          -4                             
  12800   JSR            62884                          
  12806   JMP            19669                          
  12812   NOP                                           
  12814   CPTOPSP        -36, 4                         
  12822   CONST.S        "FLEE"                         
  12830   EQUAL.SS                                      
  12832   CPTOPSP        -4, 4                          
  12840   JZ             12860                          
  12846   CPTOPSP        -4, 4                          
  12854   JMP            12876                          
  12860   CPTOPSP        -40, 4                         
  12868   CONST.S        "FL"                           
  12874   EQUAL.SS                                      
  12876   LOGOR.II                                      
  12878   JZ             12938                          
  12884   CPTOPBP        -20, 4                         
  12892   CPDOWNSP       -56, 4                         
  12900   MOVSP          -4                             
  12906   CONST.I        3                              
  12912   CPDOWNSP       -104, 4                        
  12920   MOVSP          -4                             
  12926   JSR            63097                          
  12932   JMP            19669                          
  12938   NOP                                           
  12940   CONST.I        3                              
  12946   CPTOPSP        -40, 4                         
  12954   ACTION         GetStringLeft                  
  12959   CONST.S        "RWL"                          
  12966   EQUAL.SS                                      
  12968   CPTOPSP        -4, 4                          
  12976   JZ             12996                          
  12982   CPTOPSP        -4, 4                          
  12990   JMP            13012                          
  12996   CPTOPSP        -20, 4                         
  13004   CONST.S        "RW"                           
  13010   EQUAL.SS                                      
  13012   LOGOR.II                                      
  13014   JZ             13082                          
  13020   CPTOPBP        -8, 4                          
  13028   CPDOWNSP       -56, 4                         
  13036   MOVSP          -4                             
  13042   CONST.I        1                              
  13048   CPDOWNSP       -104, 4                        
  13056   MOVSP          -4                             
  13062   CPTOPSP        -36, 4                         
  13070   JSR            63490                          
  13076   JMP            19669                          
  13082   NOP                                           
  13084   CPTOPSP        -12, 4                         
  13092   CONST.S        "SITS"                         
  13100   EQUAL.SS                                      
  13102   JZ             13218                          
  13108   CPTOPBP        -20, 4                         
  13116   CPDOWNSP       -56, 4                         
  13124   MOVSP          -4                             
  13130   CPTOPSP        -108, 68                       
  13138   JSR            20859                          
  13144   CPTOPSP        -36, 4                         
  13152   JSR            64632                          
  13158   RSADD.I                                       
  13160   RSADD.I                                       
  13162   RSADD.I                                       
  13164   RSADD.S                                       
  13166   RSADD.S                                       
  13168   RSADD.I                                       
  13170   RSADD.F                                       
  13172   RSADD.S                                       
  13174   RSADD.I                                       
  13176   RSADD.I                                       
  13178   RSADD.I                                       
  13180   RSADD.I                                       
  13182   RSADD.F                                       
  13184   RSADD.S                                       
  13186   RSADD.I                                       
  13188   RSADD.I                                       
  13190   RSADD.I                                       
  13192   JSR            19691                          
  13198   CPDOWNSP       -176, 68                       
  13206   MOVSP          -68                            
  13212   JMP            19669                          
  13218   NOP                                           
  13220   CPTOPSP        -36, 4                         
  13228   CONST.S        "EQ"                           
  13234   EQUAL.SS                                      
  13236   JZ             13420                          
  13242   CPTOPBP        -4, 4                          
  13250   CPDOWNSP       -56, 4                         
  13258   MOVSP          -4                             
  13264   CONST.I        1                              
  13270   CPDOWNSP       -104, 4                        
  13278   MOVSP          -4                             
  13284   CONST.I        0                              
  13290   JZ             13331                          
  13296   CONST.O        0x00000000                     
  13302   ACTION         GetTag                         
  13307   CONST.S        " EQUIP"                       
  13317   ADD.SS                                        
  13319   JSR            21544                          
  13325   JMP            13331                          
  13331   STORESTATE.E0  60, 108                        
  13341   JMP            13354                          
  13347   ACTION         ActionEquipMostEffectiveArmor  
  13352   RET                                           
  13354   CPTOPSP        -28, 4                         
  13362   ACTION         AssignCommand                  
  13367   STORESTATE.E0  60, 108                        
  13377   JMP            13401                          
  13383   CONST.I        0                              
  13389   ACTION         GetFirstPC                     
  13394   ACTION         ActionEquipMostDamagingMelee   
  13399   RET                                           
  13401   CPTOPSP        -28, 4                         
  13409   ACTION         AssignCommand                  
  13414   JMP            19669                          
  13420   NOP                                           
  13422   CPTOPSP        -36, 4                         
  13430   CONST.S        "UE"                           
  13436   EQUAL.SS                                      
  13438   JZ             13585                          
  13444   CPTOPBP        -8, 4                          
  13452   CPDOWNSP       -56, 4                         
  13460   MOVSP          -4                             
  13466   CONST.I        1                              
  13472   CPDOWNSP       -104, 4                        
  13480   MOVSP          -4                             
  13486   CONST.I        0                              
  13492   JZ             13535                          
  13498   CONST.O        0x00000000                     
  13504   ACTION         GetTag                         
  13509   CONST.S        " UNEQUIP"                     
  13521   ADD.SS                                        
  13523   JSR            21544                          
  13529   JMP            13535                          
  13535   CONST.O        0x00000000                     
  13541   CONST.I        5                              
  13547   ACTION         GetItemInSlot                  
  13552   ACTION         ActionUnequipItem              
  13557   CONST.O        0x00000000                     
  13563   CONST.I        4                              
  13569   ACTION         GetItemInSlot                  
  13574   ACTION         ActionUnequipItem              
  13579   JMP            19669                          
  13585   NOP                                           
  13587   CPTOPSP        -36, 4                         
  13595   CONST.S        "LOCK"                         
  13603   EQUAL.SS                                      
  13605   CPTOPSP        -4, 4                          
  13613   JZ             13633                          
  13619   CPTOPSP        -4, 4                          
  13627   JMP            13649                          
  13633   CPTOPSP        -40, 4                         
  13641   CONST.S        "lk"                           
  13647   EQUAL.SS                                      
  13649   LOGOR.II                                      
  13651   JZ             13717                          
  13657   CPTOPBP        -20, 4                         
  13665   CPDOWNSP       -56, 4                         
  13673   MOVSP          -4                             
  13679   CONST.I        2                              
  13685   CPDOWNSP       -104, 4                        
  13693   MOVSP          -4                             
  13699   CONST.I        1                              
  13705   JSR            65209                          
  13711   JMP            19669                          
  13717   NOP                                           
  13719   CPTOPSP        -36, 4                         
  13727   CONST.S        "UNLOCK"                       
  13737   EQUAL.SS                                      
  13739   CPTOPSP        -4, 4                          
  13747   JZ             13767                          
  13753   CPTOPSP        -4, 4                          
  13761   JMP            13783                          
  13767   CPTOPSP        -40, 4                         
  13775   CONST.S        "ul"                           
  13781   EQUAL.SS                                      
  13783   LOGOR.II                                      
  13785   JZ             13851                          
  13791   CPTOPBP        -20, 4                         
  13799   CPDOWNSP       -56, 4                         
  13807   MOVSP          -4                             
  13813   CONST.I        2                              
  13819   CPDOWNSP       -104, 4                        
  13827   MOVSP          -4                             
  13833   CONST.I        0                              
  13839   JSR            65209                          
  13845   JMP            19669                          
  13851   NOP                                           
  13853   CPTOPSP        -36, 4                         
  13861   CONST.S        "SLIS"                         
  13869   EQUAL.SS                                      
  13871   CPTOPSP        -4, 4                          
  13879   JZ             13899                          
  13885   CPTOPSP        -4, 4                          
  13893   JMP            13915                          
  13899   CPTOPSP        -40, 4                         
  13907   CONST.S        "sl"                           
  13913   EQUAL.SS                                      
  13915   LOGOR.II                                      
  13917   JZ             13977                          
  13923   CPTOPBP        -8, 4                          
  13931   CPDOWNSP       -56, 4                         
  13939   MOVSP          -4                             
  13945   CONST.I        1                              
  13951   CPDOWNSP       -104, 4                        
  13959   MOVSP          -4                             
  13965   JSR            65876                          
  13971   JMP            19669                          
  13977   NOP                                           
  13979   CPTOPSP        -36, 4                         
  13987   CONST.S        "REACT"                        
  13996   EQUAL.SS                                      
  13998   CPTOPSP        -4, 4                          
  14006   JZ             14026                          
  14012   CPTOPSP        -4, 4                          
  14020   JMP            14042                          
  14026   CPTOPSP        -40, 4                         
  14034   CONST.S        "RT"                           
  14040   EQUAL.SS                                      
  14042   LOGOR.II                                      
  14044   JZ             14104                          
  14050   CPTOPBP        -20, 4                         
  14058   CPDOWNSP       -56, 4                         
  14066   MOVSP          -4                             
  14072   CONST.I        2                              
  14078   CPDOWNSP       -104, 4                        
  14086   MOVSP          -4                             
  14092   JSR            67641                          
  14098   JMP            19669                          
  14104   NOP                                           
  14106   CPTOPSP        -36, 4                         
  14114   CONST.S        "DRD"                          
  14121   EQUAL.SS                                      
  14123   CPTOPSP        -4, 4                          
  14131   JZ             14151                          
  14137   CPTOPSP        -4, 4                          
  14145   JMP            14167                          
  14151   CPTOPSP        -40, 4                         
  14159   CONST.S        "DD"                           
  14165   EQUAL.SS                                      
  14167   LOGOR.II                                      
  14169   JZ             14229                          
  14175   CPTOPBP        -8, 4                          
  14183   CPDOWNSP       -56, 4                         
  14191   MOVSP          -4                             
  14197   CONST.I        1                              
  14203   CPDOWNSP       -104, 4                        
  14211   MOVSP          -4                             
  14217   JSR            69949                          
  14223   JMP            19669                          
  14229   NOP                                           
  14231   CPTOPSP        -36, 4                         
  14239   CONST.S        "NONP"                         
  14247   EQUAL.SS                                      
  14249   CPTOPSP        -4, 4                          
  14257   JZ             14277                          
  14263   CPTOPSP        -4, 4                          
  14271   JMP            14293                          
  14277   CPTOPSP        -40, 4                         
  14285   CONST.S        "NN"                           
  14291   EQUAL.SS                                      
  14293   LOGOR.II                                      
  14295   JZ             14383                          
  14301   CPTOPBP        -8, 4                          
  14309   CPDOWNSP       -56, 4                         
  14317   MOVSP          -4                             
  14323   CONST.I        1                              
  14329   CPDOWNSP       -104, 4                        
  14337   MOVSP          -4                             
  14343   CONST.I        1                              
  14349   CPDOWNSP       -52, 4                         
  14357   MOVSP          -4                             
  14363   CPTOPSP        -108, 68                       
  14371   JSR            20859                          
  14377   JMP            19669                          
  14383   NOP                                           
  14385   CPTOPSP        -36, 4                         
  14393   CONST.S        "YSNP"                         
  14401   EQUAL.SS                                      
  14403   CPTOPSP        -4, 4                          
  14411   JZ             14431                          
  14417   CPTOPSP        -4, 4                          
  14425   JMP            14447                          
  14431   CPTOPSP        -40, 4                         
  14439   CONST.S        "YN"                           
  14445   EQUAL.SS                                      
  14447   LOGOR.II                                      
  14449   JZ             14537                          
  14455   CPTOPBP        -8, 4                          
  14463   CPDOWNSP       -56, 4                         
  14471   MOVSP          -4                             
  14477   CONST.I        1                              
  14483   CPDOWNSP       -104, 4                        
  14491   MOVSP          -4                             
  14497   CONST.I        0                              
  14503   CPDOWNSP       -52, 4                         
  14511   MOVSP          -4                             
  14517   CPTOPSP        -108, 68                       
  14525   JSR            20859                          
  14531   JMP            19669                          
  14537   NOP                                           
  14539   CPTOPSP        -16, 4                         
  14547   CONST.S        "DO"                           
  14553   EQUAL.SS                                      
  14555   JZ             14623                          
  14561   CPTOPBP        -20, 4                         
  14569   CPDOWNSP       -56, 4                         
  14577   MOVSP          -4                             
  14583   CONST.I        2                              
  14589   CPDOWNSP       -104, 4                        
  14597   MOVSP          -4                             
  14603   CPTOPSP        -36, 4                         
  14611   JSR            70321                          
  14617   JMP            19669                          
  14623   NOP                                           
  14625   CPTOPSP        -36, 4                         
  14633   CONST.S        "GOSSIP"                       
  14643   EQUAL.SS                                      
  14645   CPTOPSP        -4, 4                          
  14653   JZ             14673                          
  14659   CPTOPSP        -4, 4                          
  14667   JMP            14689                          
  14673   CPTOPSP        -40, 4                         
  14681   CONST.S        "GO"                           
  14687   EQUAL.SS                                      
  14689   LOGOR.II                                      
  14691   JZ             14751                          
  14697   CPTOPBP        -8, 4                          
  14705   CPDOWNSP       -56, 4                         
  14713   MOVSP          -4                             
  14719   CONST.I        1                              
  14725   CPDOWNSP       -104, 4                        
  14733   MOVSP          -4                             
  14739   JSR            70560                          
  14745   JMP            19669                          
  14751   NOP                                           
  14753   CPTOPSP        -12, 4                         
  14761   CONST.S        "SGOS"                         
  14769   EQUAL.SS                                      
  14771   CPTOPSP        -4, 4                          
  14779   JZ             14799                          
  14785   CPTOPSP        -4, 4                          
  14793   JMP            14815                          
  14799   CPTOPSP        -20, 4                         
  14807   CONST.S        "sg"                           
  14813   EQUAL.SS                                      
  14815   LOGOR.II                                      
  14817   JZ             14885                          
  14823   CPTOPBP        -8, 4                          
  14831   CPDOWNSP       -56, 4                         
  14839   MOVSP          -4                             
  14845   CONST.I        1                              
  14851   CPDOWNSP       -104, 4                        
  14859   MOVSP          -4                             
  14865   CPTOPSP        -36, 4                         
  14873   JSR            71275                          
  14879   JMP            19669                          
  14885   NOP                                           
  14887   CPTOPSP        -12, 4                         
  14895   CONST.S        "SFAC"                         
  14903   EQUAL.SS                                      
  14905   CPTOPSP        -4, 4                          
  14913   JZ             14933                          
  14919   CPTOPSP        -4, 4                          
  14927   JMP            14949                          
  14933   CPTOPSP        -20, 4                         
  14941   CONST.S        "SF"                           
  14947   EQUAL.SS                                      
  14949   LOGOR.II                                      
  14951   JZ             15019                          
  14957   CPTOPBP        -8, 4                          
  14965   CPDOWNSP       -56, 4                         
  14973   MOVSP          -4                             
  14979   CONST.I        1                              
  14985   CPDOWNSP       -104, 4                        
  14993   MOVSP          -4                             
  14999   CPTOPSP        -36, 4                         
  15007   JSR            71522                          
  15013   JMP            19669                          
  15019   NOP                                           
  15021   CPTOPSP        -16, 4                         
  15029   CONST.S        "CB"                           
  15035   EQUAL.SS                                      
  15037   JZ             15156                          
  15043   CPTOPBP        -4, 4                          
  15051   CPDOWNSP       -56, 4                         
  15059   MOVSP          -4                             
  15065   CONST.I        3                              
  15071   CPDOWNSP       -104, 4                        
  15079   MOVSP          -4                             
  15085   CONST.I        0                              
  15091   JZ             15136                          
  15097   CONST.O        0x00000000                     
  15103   ACTION         GetTag                         
  15108   CONST.S        " CB parsed"                   
  15122   ADD.SS                                        
  15124   JSR            21544                          
  15130   JMP            15136                          
  15136   CPTOPSP        -36, 4                         
  15144   JSR            71789                          
  15150   JMP            19669                          
  15156   NOP                                           
  15158   CONST.I        3                              
  15164   CPTOPSP        -40, 4                         
  15172   ACTION         GetStringLeft                  
  15177   CONST.S        "SUM"                          
  15184   EQUAL.SS                                      
  15186   CPTOPSP        -4, 4                          
  15194   JZ             15214                          
  15200   CPTOPSP        -4, 4                          
  15208   JMP            15229                          
  15214   CPTOPSP        -24, 4                         
  15222   CONST.S        "m"                            
  15227   EQUAL.SS                                      
  15229   LOGOR.II                                      
  15231   JZ             15299                          
  15237   CPTOPBP        -20, 4                         
  15245   CPDOWNSP       -56, 4                         
  15253   MOVSP          -4                             
  15259   CONST.I        2                              
  15265   CPDOWNSP       -104, 4                        
  15273   MOVSP          -4                             
  15279   CPTOPSP        -36, 4                         
  15287   JSR            72234                          
  15293   JMP            19669                          
  15299   NOP                                           
  15301   CONST.I        3                              
  15307   CPTOPSP        -40, 4                         
  15315   ACTION         GetStringLeft                  
  15320   CONST.S        "SAY"                          
  15327   EQUAL.SS                                      
  15329   CPTOPSP        -4, 4                          
  15337   JZ             15357                          
  15343   CPTOPSP        -4, 4                          
  15351   JMP            15441                          
  15357   CPTOPSP        -24, 4                         
  15365   CONST.S        "S"                            
  15370   EQUAL.SS                                      
  15372   CPTOPSP        -4, 4                          
  15380   JZ             15409                          
  15386   CPTOPSP        -44, 4                         
  15394   ACTION         GetStringLength                
  15399   CONST.I        2                              
  15405   EQUAL.II                                      
  15407   LOGAND.II                                     
  15409   CPTOPSP        -4, 4                          
  15417   JZ             15441                          
  15423   CPTOPSP        -12, 4                         
  15431   CONST.I        0                              
  15437   NEQUAL.II                                     
  15439   LOGAND.II                                     
  15441   LOGOR.II                                      
  15443   JZ             15511                          
  15449   CPTOPBP        -8, 4                          
  15457   CPDOWNSP       -56, 4                         
  15465   MOVSP          -4                             
  15471   CONST.I        1                              
  15477   CPDOWNSP       -104, 4                        
  15485   MOVSP          -4                             
  15491   CPTOPSP        -36, 4                         
  15499   JSR            75523                          
  15505   JMP            19669                          
  15511   NOP                                           
  15513   CPTOPSP        -36, 4                         
  15521   ACTION         GetStringLength                
  15526   CONST.I        4                              
  15532   EQUAL.II                                      
  15534   CPTOPSP        -4, 4                          
  15542   JZ             15565                          
  15548   CPTOPSP        -24, 4                         
  15556   CONST.S        "S"                            
  15561   EQUAL.SS                                      
  15563   LOGAND.II                                     
  15565   JZ             15633                          
  15571   CPTOPBP        -8, 4                          
  15579   CPDOWNSP       -56, 4                         
  15587   MOVSP          -4                             
  15593   CONST.I        1                              
  15599   CPDOWNSP       -104, 4                        
  15607   MOVSP          -4                             
  15613   CPTOPSP        -36, 4                         
  15621   JSR            75868                          
  15627   JMP            19669                          
  15633   NOP                                           
  15635   CONST.I        3                              
  15641   CPTOPSP        -40, 4                         
  15649   ACTION         GetStringLeft                  
  15654   CONST.S        "VFX"                          
  15661   EQUAL.SS                                      
  15663   CPTOPSP        -4, 4                          
  15671   JZ             15691                          
  15677   CPTOPSP        -4, 4                          
  15685   JMP            15707                          
  15691   CPTOPSP        -20, 4                         
  15699   CONST.S        "VF"                           
  15705   EQUAL.SS                                      
  15707   LOGOR.II                                      
  15709   JZ             15783                          
  15715   CPTOPBP        -8, 4                          
  15723   CPDOWNSP       -56, 4                         
  15731   MOVSP          -4                             
  15737   CONST.I        1                              
  15743   CPDOWNSP       -104, 4                        
  15751   MOVSP          -4                             
  15757   CPTOPSP        -36, 4                         
  15765   CONST.I        1                              
  15771   JSR            76163                          
  15777   JMP            19669                          
  15783   NOP                                           
  15785   CPTOPSP        -12, 4                         
  15793   CONST.S        "RVFX"                         
  15801   EQUAL.SS                                      
  15803   CPTOPSP        -4, 4                          
  15811   JZ             15831                          
  15817   CPTOPSP        -4, 4                          
  15825   JMP            15847                          
  15831   CPTOPSP        -20, 4                         
  15839   CONST.S        "RV"                           
  15845   EQUAL.SS                                      
  15847   LOGOR.II                                      
  15849   JZ             15923                          
  15855   CPTOPBP        -8, 4                          
  15863   CPDOWNSP       -56, 4                         
  15871   MOVSP          -4                             
  15877   CONST.I        1                              
  15883   CPDOWNSP       -104, 4                        
  15891   MOVSP          -4                             
  15897   CPTOPSP        -36, 4                         
  15905   CONST.I        0                              
  15911   JSR            76163                          
  15917   JMP            19669                          
  15923   NOP                                           
  15925   CPTOPSP        -36, 4                         
  15933   ACTION         GetStringLength                
  15938   CONST.I        4                              
  15944   EQUAL.II                                      
  15946   CPTOPSP        -4, 4                          
  15954   JZ             15977                          
  15960   CPTOPSP        -24, 4                         
  15968   CONST.S        "V"                            
  15973   EQUAL.SS                                      
  15975   LOGAND.II                                     
  15977   JZ             16045                          
  15983   CPTOPBP        -8, 4                          
  15991   CPDOWNSP       -56, 4                         
  15999   MOVSP          -4                             
  16005   CONST.I        1                              
  16011   CPDOWNSP       -104, 4                        
  16019   MOVSP          -4                             
  16025   CPTOPSP        -36, 4                         
  16033   JSR            76940                          
  16039   JMP            19669                          
  16045   NOP                                           
  16047   CPTOPSP        -36, 4                         
  16055   ACTION         GetStringLength                
  16060   CONST.I        4                              
  16066   EQUAL.II                                      
  16068   CPTOPSP        -4, 4                          
  16076   JZ             16099                          
  16082   CPTOPSP        -24, 4                         
  16090   CONST.S        "A"                            
  16095   EQUAL.SS                                      
  16097   LOGAND.II                                     
  16099   JZ             16167                          
  16105   CPTOPBP        -8, 4                          
  16113   CPDOWNSP       -56, 4                         
  16121   MOVSP          -4                             
  16127   CONST.I        1                              
  16133   CPDOWNSP       -104, 4                        
  16141   MOVSP          -4                             
  16147   CPTOPSP        -36, 4                         
  16155   JSR            77120                          
  16161   JMP            19669                          
  16167   NOP                                           
  16169   CPTOPSP        -36, 4                         
  16177   ACTION         GetStringLength                
  16182   CONST.I        4                              
  16188   EQUAL.II                                      
  16190   CPTOPSP        -4, 4                          
  16198   JZ             16221                          
  16204   CPTOPSP        -24, 4                         
  16212   CONST.S        "I"                            
  16217   EQUAL.SS                                      
  16219   LOGAND.II                                     
  16221   JZ             16357                          
  16227   CPTOPBP        -8, 4                          
  16235   CPDOWNSP       -56, 4                         
  16243   MOVSP          -4                             
  16249   CONST.I        1                              
  16255   CPDOWNSP       -104, 4                        
  16263   MOVSP          -4                             
  16269   CPTOPSP        -108, 68                       
  16277   JSR            20859                          
  16283   CPTOPSP        -36, 4                         
  16291   JSR            77321                          
  16297   RSADD.I                                       
  16299   RSADD.I                                       
  16301   RSADD.I                                       
  16303   RSADD.S                                       
  16305   RSADD.S                                       
  16307   RSADD.I                                       
  16309   RSADD.F                                       
  16311   RSADD.S                                       
  16313   RSADD.I                                       
  16315   RSADD.I                                       
  16317   RSADD.I                                       
  16319   RSADD.I                                       
  16321   RSADD.F                                       
  16323   RSADD.S                                       
  16325   RSADD.I                                       
  16327   RSADD.I                                       
  16329   RSADD.I                                       
  16331   JSR            19691                          
  16337   CPDOWNSP       -176, 68                       
  16345   MOVSP          -68                            
  16351   JMP            19669                          
  16357   NOP                                           
  16359   CONST.I        3                              
  16365   CPTOPSP        -40, 4                         
  16373   ACTION         GetStringLeft                  
  16378   CONST.S        "COP"                          
  16385   EQUAL.SS                                      
  16387   CPTOPSP        -4, 4                          
  16395   JZ             16415                          
  16401   CPTOPSP        -4, 4                          
  16409   JMP            16430                          
  16415   CPTOPSP        -24, 4                         
  16423   CONST.S        "c"                            
  16428   EQUAL.SS                                      
  16430   LOGOR.II                                      
  16432   JZ             16500                          
  16438   CPTOPBP        -8, 4                          
  16446   CPDOWNSP       -56, 4                         
  16454   MOVSP          -4                             
  16460   CONST.I        1                              
  16466   CPDOWNSP       -104, 4                        
  16474   MOVSP          -4                             
  16480   CPTOPSP        -36, 4                         
  16488   JSR            77583                          
  16494   JMP            19669                          
  16500   NOP                                           
  16502   CPTOPSP        -16, 4                         
  16510   CONST.S        "CO"                           
  16516   EQUAL.SS                                      
  16518   JZ             16634                          
  16524   CPTOPBP        -20, 4                         
  16532   CPDOWNSP       -56, 4                         
  16540   MOVSP          -4                             
  16546   CONST.I        2                              
  16552   CPDOWNSP       -104, 4                        
  16560   MOVSP          -4                             
  16566   CPTOPSP        -36, 4                         
  16574   ACTION         GetStringLength                
  16579   CONST.I        2                              
  16585   SUB.II                                        
  16587   CPTOPSP        -40, 4                         
  16595   ACTION         GetStringRight                 
  16600   CPDOWNSP       -36, 4                         
  16608   MOVSP          -4                             
  16614   CPTOPSP        -32, 4                         
  16622   JSR            32478                          
  16628   JMP            19669                          
  16634   NOP                                           
  16636   CONST.I        4                              
  16642   CPTOPSP        -40, 4                         
  16650   ACTION         GetStringLeft                  
  16655   CONST.S        "WAIT"                         
  16663   EQUAL.SS                                      
  16665   CPTOPSP        -4, 4                          
  16673   JZ             16693                          
  16679   CPTOPSP        -4, 4                          
  16687   JMP            16709                          
  16693   CPTOPSP        -20, 4                         
  16701   CONST.S        "WT"                           
  16707   EQUAL.SS                                      
  16709   LOGOR.II                                      
  16711   JZ             16847                          
  16717   CPTOPBP        -16, 4                         
  16725   CPDOWNSP       -56, 4                         
  16733   MOVSP          -4                             
  16739   CONST.I        1                              
  16745   CPDOWNSP       -104, 4                        
  16753   MOVSP          -4                             
  16759   CPTOPSP        -108, 68                       
  16767   JSR            20859                          
  16773   CPTOPSP        -36, 4                         
  16781   JSR            78057                          
  16787   RSADD.I                                       
  16789   RSADD.I                                       
  16791   RSADD.I                                       
  16793   RSADD.S                                       
  16795   RSADD.S                                       
  16797   RSADD.I                                       
  16799   RSADD.F                                       
  16801   RSADD.S                                       
  16803   RSADD.I                                       
  16805   RSADD.I                                       
  16807   RSADD.I                                       
  16809   RSADD.I                                       
  16811   RSADD.F                                       
  16813   RSADD.S                                       
  16815   RSADD.I                                       
  16817   RSADD.I                                       
  16819   RSADD.I                                       
  16821   JSR            19691                          
  16827   CPDOWNSP       -176, 68                       
  16835   MOVSP          -68                            
  16841   JMP            19669                          
  16847   NOP                                           
  16849   CPTOPSP        -16, 4                         
  16857   CONST.S        "WP"                           
  16863   EQUAL.SS                                      
  16865   JZ             17001                          
  16871   CPTOPBP        -8, 4                          
  16879   CPDOWNSP       -56, 4                         
  16887   MOVSP          -4                             
  16893   CONST.I        1                              
  16899   CPDOWNSP       -104, 4                        
  16907   MOVSP          -4                             
  16913   CPTOPSP        -108, 68                       
  16921   JSR            20859                          
  16927   CPTOPSP        -36, 4                         
  16935   JSR            78665                          
  16941   RSADD.I                                       
  16943   RSADD.I                                       
  16945   RSADD.I                                       
  16947   RSADD.S                                       
  16949   RSADD.S                                       
  16951   RSADD.I                                       
  16953   RSADD.F                                       
  16955   RSADD.S                                       
  16957   RSADD.I                                       
  16959   RSADD.I                                       
  16961   RSADD.I                                       
  16963   RSADD.I                                       
  16965   RSADD.F                                       
  16967   RSADD.S                                       
  16969   RSADD.I                                       
  16971   RSADD.I                                       
  16973   RSADD.I                                       
  16975   JSR            19691                          
  16981   CPDOWNSP       -176, 68                       
  16989   MOVSP          -68                            
  16995   JMP            19669                          
  17001   NOP                                           
  17003   CONST.I        3                              
  17009   CPTOPSP        -40, 4                         
  17017   ACTION         GetStringLeft                  
  17022   CONST.S        "CLO"                          
  17029   EQUAL.SS                                      
  17031   CPTOPSP        -4, 4                          
  17039   JZ             17059                          
  17045   CPTOPSP        -4, 4                          
  17053   JMP            17074                          
  17059   CPTOPSP        -24, 4                         
  17067   CONST.S        "W"                            
  17072   EQUAL.SS                                      
  17074   LOGOR.II                                      
  17076   JZ             17144                          
  17082   CPTOPBP        -8, 4                          
  17090   CPDOWNSP       -56, 4                         
  17098   MOVSP          -4                             
  17104   CONST.I        1                              
  17110   CPDOWNSP       -104, 4                        
  17118   MOVSP          -4                             
  17124   CPTOPSP        -36, 4                         
  17132   JSR            79053                          
  17138   JMP            19669                          
  17144   NOP                                           
  17146   CPTOPSP        -20, 4                         
  17154   CONST.S        "@"                            
  17159   EQUAL.SS                                      
  17161   JZ             17328                          
  17167   CPTOPBP        -8, 4                          
  17175   CPDOWNSP       -56, 4                         
  17183   MOVSP          -4                             
  17189   CONST.I        1                              
  17195   CPDOWNSP       -104, 4                        
  17203   MOVSP          -4                             
  17209   CPTOPSP        -108, 68                       
  17217   JSR            20859                          
  17223   CONST.O        0x00000000                     
  17229   CPTOPSP        -40, 4                         
  17237   ACTION         GetStringLength                
  17242   CONST.I        1                              
  17248   SUB.II                                        
  17250   CPTOPSP        -44, 4                         
  17258   ACTION         GetStringRight                 
  17263   ACTION         ExecuteScript                  
  17268   RSADD.I                                       
  17270   RSADD.I                                       
  17272   RSADD.I                                       
  17274   RSADD.S                                       
  17276   RSADD.S                                       
  17278   RSADD.I                                       
  17280   RSADD.F                                       
  17282   RSADD.S                                       
  17284   RSADD.I                                       
  17286   RSADD.I                                       
  17288   RSADD.I                                       
  17290   RSADD.I                                       
  17292   RSADD.F                                       
  17294   RSADD.S                                       
  17296   RSADD.I                                       
  17298   RSADD.I                                       
  17300   RSADD.I                                       
  17302   JSR            19691                          
  17308   CPDOWNSP       -176, 68                       
  17316   MOVSP          -68                            
  17322   JMP            19669                          
  17328   NOP                                           
  17330   CPTOPSP        -16, 4                         
  17338   CONST.S        "RC"                           
  17344   EQUAL.SS                                      
  17346   JZ             17482                          
  17352   CPTOPBP        -8, 4                          
  17360   CPDOWNSP       -56, 4                         
  17368   MOVSP          -4                             
  17374   CONST.I        1                              
  17380   CPDOWNSP       -104, 4                        
  17388   MOVSP          -4                             
  17394   CPTOPSP        -108, 68                       
  17402   JSR            20859                          
  17408   CPTOPSP        -36, 4                         
  17416   JSR            79471                          
  17422   RSADD.I                                       
  17424   RSADD.I                                       
  17426   RSADD.I                                       
  17428   RSADD.S                                       
  17430   RSADD.S                                       
  17432   RSADD.I                                       
  17434   RSADD.F                                       
  17436   RSADD.S                                       
  17438   RSADD.I                                       
  17440   RSADD.I                                       
  17442   RSADD.I                                       
  17444   RSADD.I                                       
  17446   RSADD.F                                       
  17448   RSADD.S                                       
  17450   RSADD.I                                       
  17452   RSADD.I                                       
  17454   RSADD.I                                       
  17456   JSR            19691                          
  17462   CPDOWNSP       -176, 68                       
  17470   MOVSP          -68                            
  17476   JMP            19669                          
  17482   NOP                                           
  17484   CPTOPSP        -20, 4                         
  17492   CONST.S        "!"                            
  17497   EQUAL.SS                                      
  17499   JZ             17635                          
  17505   CPTOPBP        -8, 4                          
  17513   CPDOWNSP       -56, 4                         
  17521   MOVSP          -4                             
  17527   CONST.I        1                              
  17533   CPDOWNSP       -104, 4                        
  17541   MOVSP          -4                             
  17547   CPTOPSP        -108, 68                       
  17555   JSR            20859                          
  17561   CPTOPSP        -36, 4                         
  17569   JSR            80195                          
  17575   RSADD.I                                       
  17577   RSADD.I                                       
  17579   RSADD.I                                       
  17581   RSADD.S                                       
  17583   RSADD.S                                       
  17585   RSADD.I                                       
  17587   RSADD.F                                       
  17589   RSADD.S                                       
  17591   RSADD.I                                       
  17593   RSADD.I                                       
  17595   RSADD.I                                       
  17597   RSADD.I                                       
  17599   RSADD.F                                       
  17601   RSADD.S                                       
  17603   RSADD.I                                       
  17605   RSADD.I                                       
  17607   RSADD.I                                       
  17609   JSR            19691                          
  17615   CPDOWNSP       -176, 68                       
  17623   MOVSP          -68                            
  17629   JMP            19669                          
  17635   NOP                                           
  17637   CPTOPSP        -20, 4                         
  17645   CONST.S        "+"                            
  17650   EQUAL.SS                                      
  17652   JZ             17788                          
  17658   CPTOPBP        -8, 4                          
  17666   CPDOWNSP       -56, 4                         
  17674   MOVSP          -4                             
  17680   CONST.I        1                              
  17686   CPDOWNSP       -104, 4                        
  17694   MOVSP          -4                             
  17700   CPTOPSP        -108, 68                       
  17708   JSR            20859                          
  17714   CPTOPSP        -36, 4                         
  17722   JSR            81338                          
  17728   RSADD.I                                       
  17730   RSADD.I                                       
  17732   RSADD.I                                       
  17734   RSADD.S                                       
  17736   RSADD.S                                       
  17738   RSADD.I                                       
  17740   RSADD.F                                       
  17742   RSADD.S                                       
  17744   RSADD.I                                       
  17746   RSADD.I                                       
  17748   RSADD.I                                       
  17750   RSADD.I                                       
  17752   RSADD.F                                       
  17754   RSADD.S                                       
  17756   RSADD.I                                       
  17758   RSADD.I                                       
  17760   RSADD.I                                       
  17762   JSR            19691                          
  17768   CPDOWNSP       -176, 68                       
  17776   MOVSP          -68                            
  17782   JMP            19669                          
  17788   NOP                                           
  17790   CPTOPSP        -20, 4                         
  17798   CONST.S        "-"                            
  17803   EQUAL.SS                                      
  17805   JZ             17941                          
  17811   CPTOPBP        -8, 4                          
  17819   CPDOWNSP       -56, 4                         
  17827   MOVSP          -4                             
  17833   CONST.I        1                              
  17839   CPDOWNSP       -104, 4                        
  17847   MOVSP          -4                             
  17853   CPTOPSP        -108, 68                       
  17861   JSR            20859                          
  17867   CPTOPSP        -36, 4                         
  17875   JSR            82308                          
  17881   RSADD.I                                       
  17883   RSADD.I                                       
  17885   RSADD.I                                       
  17887   RSADD.S                                       
  17889   RSADD.S                                       
  17891   RSADD.I                                       
  17893   RSADD.F                                       
  17895   RSADD.S                                       
  17897   RSADD.I                                       
  17899   RSADD.I                                       
  17901   RSADD.I                                       
  17903   RSADD.I                                       
  17905   RSADD.F                                       
  17907   RSADD.S                                       
  17909   RSADD.I                                       
  17911   RSADD.I                                       
  17913   RSADD.I                                       
  17915   JSR            19691                          
  17921   CPDOWNSP       -176, 68                       
  17929   MOVSP          -68                            
  17935   JMP            19669                          
  17941   NOP                                           
  17943   CPTOPSP        -20, 4                         
  17951   CONST.S        "&"                            
  17956   EQUAL.SS                                      
  17958   JZ             18094                          
  17964   CPTOPBP        -8, 4                          
  17972   CPDOWNSP       -56, 4                         
  17980   MOVSP          -4                             
  17986   CONST.I        1                              
  17992   CPDOWNSP       -104, 4                        
  18000   MOVSP          -4                             
  18006   CPTOPSP        -108, 68                       
  18014   JSR            20859                          
  18020   CPTOPSP        -36, 4                         
  18028   JSR            83125                          
  18034   RSADD.I                                       
  18036   RSADD.I                                       
  18038   RSADD.I                                       
  18040   RSADD.S                                       
  18042   RSADD.S                                       
  18044   RSADD.I                                       
  18046   RSADD.F                                       
  18048   RSADD.S                                       
  18050   RSADD.I                                       
  18052   RSADD.I                                       
  18054   RSADD.I                                       
  18056   RSADD.I                                       
  18058   RSADD.F                                       
  18060   RSADD.S                                       
  18062   RSADD.I                                       
  18064   RSADD.I                                       
  18066   RSADD.I                                       
  18068   JSR            19691                          
  18074   CPDOWNSP       -176, 68                       
  18082   MOVSP          -68                            
  18088   JMP            19669                          
  18094   NOP                                           
  18096   CPTOPSP        -12, 4                         
  18104   CONST.S        "CAST"                         
  18112   EQUAL.SS                                      
  18114   CPTOPSP        -4, 4                          
  18122   JZ             18142                          
  18128   CPTOPSP        -4, 4                          
  18136   JMP            18158                          
  18142   CPTOPSP        -20, 4                         
  18150   CONST.S        "C/"                           
  18156   EQUAL.SS                                      
  18158   LOGOR.II                                      
  18160   JZ             18356                          
  18166   CPTOPBP        -20, 4                         
  18174   CPDOWNSP       -56, 4                         
  18182   MOVSP          -4                             
  18188   CONST.I        2                              
  18194   CPDOWNSP       -104, 4                        
  18202   MOVSP          -4                             
  18208   CPTOPSP        -12, 4                         
  18216   CONST.S        "CAST"                         
  18224   EQUAL.SS                                      
  18226   JZ             18286                          
  18232   CPTOPSP        -36, 4                         
  18240   ACTION         GetStringLength                
  18245   CONST.I        4                              
  18251   SUB.II                                        
  18253   CPTOPSP        -40, 4                         
  18261   ACTION         GetStringRight                 
  18266   CPDOWNSP       -36, 4                         
  18274   MOVSP          -4                             
  18280   JMP            18336                          
  18286   NOP                                           
  18288   CPTOPSP        -36, 4                         
  18296   ACTION         GetStringLength                
  18301   CONST.I        2                              
  18307   SUB.II                                        
  18309   CPTOPSP        -40, 4                         
  18317   ACTION         GetStringRight                 
  18322   CPDOWNSP       -36, 4                         
  18330   MOVSP          -4                             
  18336   CPTOPSP        -32, 4                         
  18344   JSR            87834                          
  18350   JMP            19669                          
  18356   NOP                                           
  18358   CONST.I        3                              
  18364   CPTOPSP        -40, 4                         
  18372   ACTION         GetStringLeft                  
  18377   CONST.S        "LAG"                          
  18384   EQUAL.SS                                      
  18386   CPTOPSP        -4, 4                          
  18394   JZ             18414                          
  18400   CPTOPSP        -4, 4                          
  18408   JMP            18429                          
  18414   CPTOPSP        -24, 4                         
  18422   CONST.S        "L"                            
  18427   EQUAL.SS                                      
  18429   LOGOR.II                                      
  18431   JZ             18545                          
  18437   CPTOPBP        -8, 4                          
  18445   CPDOWNSP       -56, 4                         
  18453   MOVSP          -4                             
  18459   CONST.I        1                              
  18465   CPDOWNSP       -104, 4                        
  18473   MOVSP          -4                             
  18479   CONST.I        1                              
  18485   CPTOPSP        -40, 4                         
  18493   ACTION         GetStringRight                 
  18498   CPDOWNSP       -36, 4                         
  18506   MOVSP          -4                             
  18512   CPTOPSP        -32, 4                         
  18520   ACTION         StringToInt                    
  18525   CPDOWNSP       -80, 4                         
  18533   MOVSP          -4                             
  18539   JMP            19669                          
  18545   NOP                                           
  18547   CPTOPSP        -16, 4                         
  18555   CONST.S        "Cc"                           
  18561   EQUAL.SS                                      
  18563   JZ             18631                          
  18569   CPTOPBP        -8, 4                          
  18577   CPDOWNSP       -56, 4                         
  18585   MOVSP          -4                             
  18591   CONST.I        1                              
  18597   CPDOWNSP       -104, 4                        
  18605   MOVSP          -4                             
  18611   CPTOPSP        -36, 4                         
  18619   JSR            94404                          
  18625   JMP            19669                          
  18631   NOP                                           
  18633   CPTOPSP        -16, 4                         
  18641   CONST.S        "CO"                           
  18647   EQUAL.SS                                      
  18649   JZ             18743                          
  18655   CPTOPBP        -8, 4                          
  18663   CPDOWNSP       -56, 4                         
  18671   MOVSP          -4                             
  18677   CONST.I        1                              
  18683   CPDOWNSP       -104, 4                        
  18691   MOVSP          -4                             
  18697   CPTOPSP        -36, 4                         
  18705   ACTION         GetStringLength                
  18710   CONST.I        2                              
  18716   SUB.II                                        
  18718   CPTOPSP        -40, 4                         
  18726   ACTION         GetStringRight                 
  18731   JSR            32478                          
  18737   JMP            19669                          
  18743   NOP                                           
  18745   CPTOPSP        -12, 4                         
  18753   CONST.S        "POLY"                         
  18761   EQUAL.SS                                      
  18763   CPTOPSP        -4, 4                          
  18771   JZ             18791                          
  18777   CPTOPSP        -4, 4                          
  18785   JMP            18807                          
  18791   CPTOPSP        -20, 4                         
  18799   CONST.S        "PY"                           
  18805   EQUAL.SS                                      
  18807   LOGOR.II                                      
  18809   JZ             18877                          
  18815   CPTOPBP        -20, 4                         
  18823   CPDOWNSP       -56, 4                         
  18831   MOVSP          -4                             
  18837   CONST.I        1                              
  18843   CPDOWNSP       -104, 4                        
  18851   MOVSP          -4                             
  18857   CPTOPSP        -36, 4                         
  18865   JSR            94884                          
  18871   JMP            19669                          
  18877   NOP                                           
  18879   CPTOPSP        -16, 4                         
  18887   CONST.S        "BS"                           
  18893   EQUAL.SS                                      
  18895   JZ             19017                          
  18901   CPTOPBP        -16, 4                         
  18909   CPDOWNSP       -56, 4                         
  18917   MOVSP          -4                             
  18923   CONST.I        1                              
  18929   CPDOWNSP       -104, 4                        
  18937   MOVSP          -4                             
  18943   CPTOPSP        -36, 4                         
  18951   JSR            97079                          
  18957   RSADD.I                                       
  18959   RSADD.I                                       
  18961   RSADD.I                                       
  18963   RSADD.S                                       
  18965   RSADD.S                                       
  18967   RSADD.I                                       
  18969   RSADD.F                                       
  18971   RSADD.S                                       
  18973   RSADD.I                                       
  18975   RSADD.I                                       
  18977   RSADD.I                                       
  18979   RSADD.I                                       
  18981   RSADD.F                                       
  18983   RSADD.S                                       
  18985   RSADD.I                                       
  18987   RSADD.I                                       
  18989   RSADD.I                                       
  18991   JSR            19691                          
  18997   CPDOWNSP       -176, 68                       
  19005   MOVSP          -68                            
  19011   JMP            19669                          
  19017   NOP                                           
  19019   CPTOPSP        -20, 4                         
  19027   CONST.S        "$"                            
  19032   EQUAL.SS                                      
  19034   JZ             19102                          
  19040   CPTOPBP        -8, 4                          
  19048   CPDOWNSP       -56, 4                         
  19056   MOVSP          -4                             
  19062   CONST.I        1                              
  19068   CPDOWNSP       -104, 4                        
  19076   MOVSP          -4                             
  19082   CPTOPSP        -36, 4                         
  19090   JSR            65999                          
  19096   JMP            19669                          
  19102   NOP                                           
  19104   CPTOPSP        -16, 4                         
  19112   CONST.S        "BM"                           
  19118   EQUAL.SS                                      
  19120   JZ             19188                          
  19126   CPTOPBP        -8, 4                          
  19134   CPDOWNSP       -56, 4                         
  19142   MOVSP          -4                             
  19148   CONST.I        1                              
  19154   CPDOWNSP       -104, 4                        
  19162   MOVSP          -4                             
  19168   CPTOPSP        -36, 4                         
  19176   JSR            100226                         
  19182   JMP            19669                          
  19188   NOP                                           
  19190   CPTOPSP        -16, 4                         
  19198   CONST.S        "FX"                           
  19204   EQUAL.SS                                      
  19206   CPTOPSP        -4, 4                          
  19214   JZ             19234                          
  19220   CPTOPSP        -4, 4                          
  19228   JMP            19252                          
  19234   CPTOPSP        -16, 4                         
  19242   CONST.S        "FXAR"                         
  19250   EQUAL.SS                                      
  19252   LOGOR.II                                      
  19254   JZ             19322                          
  19260   CPTOPBP        -8, 4                          
  19268   CPDOWNSP       -56, 4                         
  19276   MOVSP          -4                             
  19282   CONST.I        1                              
  19288   CPDOWNSP       -104, 4                        
  19296   MOVSP          -4                             
  19302   CPTOPSP        -36, 4                         
  19310   JSR            100640                         
  19316   JMP            19669                          
  19322   NOP                                           
  19324   CPTOPSP        -16, 4                         
  19332   CONST.S        "PF"                           
  19338   EQUAL.SS                                      
  19340   JZ             19408                          
  19346   CPTOPBP        -8, 4                          
  19354   CPDOWNSP       -56, 4                         
  19362   MOVSP          -4                             
  19368   CONST.I        1                              
  19374   CPDOWNSP       -104, 4                        
  19382   MOVSP          -4                             
  19388   CPTOPSP        -36, 4                         
  19396   JSR            101045                         
  19402   JMP            19669                          
  19408   NOP                                           
  19410   CPTOPSP        -16, 4                         
  19418   CONST.S        "TK"                           
  19424   EQUAL.SS                                      
  19426   CPTOPSP        -4, 4                          
  19434   JZ             19454                          
  19440   CPTOPSP        -4, 4                          
  19448   JMP            19472                          
  19454   CPTOPSP        -16, 4                         
  19462   CONST.S        "TAKE"                         
  19470   EQUAL.SS                                      
  19472   LOGOR.II                                      
  19474   JZ             19542                          
  19480   CPTOPBP        -20, 4                         
  19488   CPDOWNSP       -56, 4                         
  19496   MOVSP          -4                             
  19502   CONST.I        2                              
  19508   CPDOWNSP       -104, 4                        
  19516   MOVSP          -4                             
  19522   CPTOPSP        -36, 4                         
  19530   JSR            102119                         
  19536   JMP            19669                          
  19542   NOP                                           
  19544   CPTOPSP        -16, 4                         
  19552   CONST.S        "MA"                           
  19558   EQUAL.SS                                      
  19560   CPTOPSP        -4, 4                          
  19568   JZ             19588                          
  19574   CPTOPSP        -4, 4                          
  19582   JMP            19607                          
  19588   CPTOPSP        -40, 4                         
  19596   CONST.S        "MAREA"                        
  19605   EQUAL.SS                                      
  19607   LOGOR.II                                      
  19609   JZ             19669                          
  19615   CPTOPBP        -8, 4                          
  19623   CPDOWNSP       -56, 4                         
  19631   MOVSP          -4                             
  19637   CONST.I        1                              
  19643   CPDOWNSP       -104, 4                        
  19651   MOVSP          -4                             
  19657   JSR            102570                         
  19663   JMP            19669                          
  19669   CPTOPSP        -108, 68                       
  19677   JSR            20859                          
  19683   MOVSP          -108                           
  19689   RET                                           
  19691   RSADD.I                                       
  19693   RSADD.I                                       
  19695   RSADD.I                                       
  19697   RSADD.S                                       
  19699   RSADD.S                                       
  19701   RSADD.I                                       
  19703   RSADD.F                                       
  19705   RSADD.S                                       
  19707   RSADD.I                                       
  19709   RSADD.I                                       
  19711   RSADD.I                                       
  19713   RSADD.I                                       
  19715   RSADD.F                                       
  19717   RSADD.S                                       
  19719   RSADD.I                                       
  19721   RSADD.I                                       
  19723   RSADD.I                                       
  19725   CONST.S        "nGNBState"                    
  19738   CONST.O        0x00000000                     
  19744   ACTION         GetLocalInt                    
  19749   CPDOWNSP       -72, 4                         
  19757   MOVSP          -4                             
  19763   CONST.S        "nGNBHBCount"                  
  19778   CONST.O        0x00000000                     
  19784   ACTION         GetLocalInt                    
  19789   CPDOWNSP       -68, 4                         
  19797   MOVSP          -4                             
  19803   CONST.S        "nGNBMaxHB"                    
  19816   CONST.O        0x00000000                     
  19822   ACTION         GetLocalInt                    
  19827   CPDOWNSP       -64, 4                         
  19835   MOVSP          -4                             
  19841   CONST.S        "nGNBLagMeth"                  
  19856   CONST.O        0x00000000                     
  19862   ACTION         GetLocalInt                    
  19867   CPDOWNSP       -40, 4                         
  19875   MOVSP          -4                             
  19881   CONST.S        "sGNBActions"                  
  19896   CONST.O        0x00000000                     
  19902   ACTION         GetLocalString                 
  19907   CPDOWNSP       -60, 4                         
  19915   MOVSP          -4                             
  19921   CONST.S        "sGNBHours"                    
  19934   CONST.O        0x00000000                     
  19940   ACTION         GetLocalString                 
  19945   CPDOWNSP       -44, 4                         
  19953   MOVSP          -4                             
  19959   CONST.S        "sGNBDTag"                     
  19971   CONST.O        0x00000000                     
  19977   ACTION         GetLocalString                 
  19982   CPDOWNSP       -56, 4                         
  19990   MOVSP          -4                             
  19996   CONST.S        "fGNBPause"                    
  20009   CONST.O        0x00000000                     
  20015   ACTION         GetLocalFloat                  
  20020   CPDOWNSP       -48, 4                         
  20028   MOVSP          -4                             
  20034   CONST.S        "nGNBLagCount"                 
  20050   CONST.O        0x00000000                     
  20056   ACTION         GetLocalInt                    
  20061   CPDOWNSP       -36, 4                         
  20069   MOVSP          -4                             
  20075   CONST.S        "nWaitFullHB"                  
  20090   CONST.O        0x00000000                     
  20096   ACTION         GetLocalInt                    
  20101   CPDOWNSP       -32, 4                         
  20109   MOVSP          -4                             
  20115   CONST.S        "nGNBRun"                      
  20126   CONST.O        0x00000000                     
  20132   ACTION         GetLocalInt                    
  20137   CPDOWNSP       -52, 4                         
  20145   MOVSP          -4                             
  20151   CONST.S        "nASMethod"                    
  20164   CONST.O        0x00000000                     
  20170   ACTION         GetLocalInt                    
  20175   CPDOWNSP       -28, 4                         
  20183   MOVSP          -4                             
  20189   CONST.S        "fDist"                        
  20198   CONST.O        0x00000000                     
  20204   ACTION         GetLocalFloat                  
  20209   CPDOWNSP       -24, 4                         
  20217   MOVSP          -4                             
  20223   CONST.S        "sGNBAct"                      
  20234   CONST.O        0x00000000                     
  20240   ACTION         GetLocalString                 
  20245   CPDOWNSP       -20, 4                         
  20253   MOVSP          -4                             
  20259   CONST.S        "nGNBCState"                   
  20273   CONST.O        0x00000000                     
  20279   ACTION         GetLocalInt                    
  20284   CPDOWNSP       -16, 4                         
  20292   MOVSP          -4                             
  20298   CONST.S        "nNN"                          
  20305   CONST.O        0x00000000                     
  20311   ACTION         GetLocalInt                    
  20316   CPDOWNSP       -12, 4                         
  20324   MOVSP          -4                             
  20330   CONST.S        "nGNBLDest"                    
  20343   CONST.O        0x00000000                     
  20349   ACTION         GetLocalInt                    
  20354   CPDOWNSP       -8, 4                          
  20362   MOVSP          -4                             
  20368   CPTOPSP        -68, 68                        
  20376   CPDOWNSP       -204, 68                       
  20384   MOVSP          -136                           
  20390   JMP            20408                          
  20396   MOVSP          -68                            
  20402   MOVSP          -68                            
  20408   RET                                           
  20410   RSADD.S                                       
  20412   CONST.S        ""                             
  20416   CPDOWNSP       -8, 4                          
  20424   MOVSP          -4                             
  20430   RSADD.S                                       
  20432   CPTOPSP        -12, 4                         
  20440   CPDOWNSP       -8, 4                          
  20448   MOVSP          -4                             
  20454   CPTOPSP        -4, 4                          
  20462   ACTION         GetStringLength                
  20467   CONST.I        0                              
  20473   GT.II                                         
  20475   CPTOPSP        -4, 4                          
  20483   JZ             20517                          
  20489   CONST.I        1                              
  20495   CPTOPSP        -12, 4                         
  20503   ACTION         GetStringLeft                  
  20508   CONST.S        "."                            
  20513   NEQUAL.SS                                     
  20515   LOGAND.II                                     
  20517   JZ             20620                          
  20523   CPTOPSP        -8, 4                          
  20531   CONST.I        1                              
  20537   CPTOPSP        -12, 4                         
  20545   ACTION         GetStringLeft                  
  20550   ADD.SS                                        
  20552   CPDOWNSP       -12, 4                         
  20560   MOVSP          -4                             
  20566   CPTOPSP        -4, 4                          
  20574   ACTION         GetStringLength                
  20579   CONST.I        1                              
  20585   SUB.II                                        
  20587   CPTOPSP        -8, 4                          
  20595   ACTION         GetStringRight                 
  20600   CPDOWNSP       -8, 4                          
  20608   MOVSP          -4                             
  20614   JMP            20454                          
  20620   CPTOPSP        -8, 4                          
  20628   CPDOWNSP       -20, 4                         
  20636   MOVSP          -12                            
  20642   JMP            20660                          
  20648   MOVSP          -4                             
  20654   MOVSP          -8                             
  20660   MOVSP          -4                             
  20666   RET                                           
  20668   RSADD.S                                       
  20670   CPTOPSP        -8, 4                          
  20678   ACTION         GetStringLength                
  20683   CPTOPSP        -16, 4                         
  20691   ACTION         GetStringLength                
  20696   SUB.II                                        
  20698   CPTOPSP        -12, 4                         
  20706   ACTION         GetStringRight                 
  20711   CPDOWNSP       -8, 4                          
  20719   MOVSP          -4                             
  20725   CONST.I        1                              
  20731   CPTOPSP        -8, 4                          
  20739   ACTION         GetStringLeft                  
  20744   CONST.S        "."                            
  20749   EQUAL.SS                                      
  20751   JZ             20811                          
  20757   CPTOPSP        -4, 4                          
  20765   ACTION         GetStringLength                
  20770   CONST.I        1                              
  20776   SUB.II                                        
  20778   CPTOPSP        -8, 4                          
  20786   ACTION         GetStringRight                 
  20791   CPDOWNSP       -8, 4                          
  20799   MOVSP          -4                             
  20805   JMP            20811                          
  20811   CPTOPSP        -4, 4                          
  20819   CPDOWNSP       -20, 4                         
  20827   MOVSP          -8                             
  20833   JMP            20851                          
  20839   MOVSP          -4                             
  20845   MOVSP          -4                             
  20851   MOVSP          -8                             
  20857   RET                                           
  20859   CPTOPSP        -68, 68                        
  20867   DESTRUCT       68, 0, 4                       
  20875   CONST.S        "nGNBState"                    
  20888   CONST.O        0x00000000                     
  20894   ACTION         SetLocalInt                    
  20899   CPTOPSP        -68, 68                        
  20907   DESTRUCT       68, 4, 4                       
  20915   CONST.S        "nGNBHBCount"                  
  20930   CONST.O        0x00000000                     
  20936   ACTION         SetLocalInt                    
  20941   CPTOPSP        -68, 68                        
  20949   DESTRUCT       68, 8, 4                       
  20957   CONST.S        "nGNBMaxHB"                    
  20970   CONST.O        0x00000000                     
  20976   ACTION         SetLocalInt                    
  20981   CPTOPSP        -68, 68                        
  20989   DESTRUCT       68, 32, 4                      
  20997   CONST.S        "nGNBLagMeth"                  
  21012   CONST.O        0x00000000                     
  21018   ACTION         SetLocalInt                    
  21023   CPTOPSP        -68, 68                        
  21031   DESTRUCT       68, 12, 4                      
  21039   CONST.S        "sGNBActions"                  
  21054   CONST.O        0x00000000                     
  21060   ACTION         SetLocalString                 
  21065   CPTOPSP        -68, 68                        
  21073   DESTRUCT       68, 28, 4                      
  21081   CONST.S        "sGNBHours"                    
  21094   CONST.O        0x00000000                     
  21100   ACTION         SetLocalString                 
  21105   CPTOPSP        -68, 68                        
  21113   DESTRUCT       68, 16, 4                      
  21121   CONST.S        "sGNBDTag"                     
  21133   CONST.O        0x00000000                     
  21139   ACTION         SetLocalString                 
  21144   CPTOPSP        -68, 68                        
  21152   DESTRUCT       68, 24, 4                      
  21160   CONST.S        "fGNBPause"                    
  21173   CONST.O        0x00000000                     
  21179   ACTION         SetLocalFloat                  
  21184   CPTOPSP        -68, 68                        
  21192   DESTRUCT       68, 36, 4                      
  21200   CONST.S        "nGNBLagCount"                 
  21216   CONST.O        0x00000000                     
  21222   ACTION         SetLocalInt                    
  21227   CPTOPSP        -68, 68                        
  21235   DESTRUCT       68, 40, 4                      
  21243   CONST.S        "nWaitFullHB"                  
  21258   CONST.O        0x00000000                     
  21264   ACTION         SetLocalInt                    
  21269   CPTOPSP        -68, 68                        
  21277   DESTRUCT       68, 20, 4                      
  21285   CONST.S        "nGNBRun"                      
  21296   CONST.O        0x00000000                     
  21302   ACTION         SetLocalInt                    
  21307   CPTOPSP        -68, 68                        
  21315   DESTRUCT       68, 44, 4                      
  21323   CONST.S        "nASMethod"                    
  21336   CONST.O        0x00000000                     
  21342   ACTION         SetLocalInt                    
  21347   CPTOPSP        -68, 68                        
  21355   DESTRUCT       68, 48, 4                      
  21363   CONST.S        "fDist"                        
  21372   CONST.O        0x00000000                     
  21378   ACTION         SetLocalFloat                  
  21383   CPTOPSP        -68, 68                        
  21391   DESTRUCT       68, 52, 4                      
  21399   CONST.S        "sGNBAct"                      
  21410   CONST.O        0x00000000                     
  21416   ACTION         SetLocalString                 
  21421   CPTOPSP        -68, 68                        
  21429   DESTRUCT       68, 56, 4                      
  21437   CONST.S        "nGNBCState"                   
  21451   CONST.O        0x00000000                     
  21457   ACTION         SetLocalInt                    
  21462   CPTOPSP        -68, 68                        
  21470   DESTRUCT       68, 60, 4                      
  21478   CONST.S        "nNN"                          
  21485   CONST.O        0x00000000                     
  21491   ACTION         SetLocalInt                    
  21496   CPTOPSP        -68, 68                        
  21504   DESTRUCT       68, 64, 4                      
  21512   CONST.S        "nGNBLDest"                    
  21525   CONST.O        0x00000000                     
  21531   ACTION         SetLocalInt                    
  21536   MOVSP          -68                            
  21542   RET                                           
  21544   CONST.I        0                              
  21550   JZ             22329                          
  21556   RSADD.O                                       
  21558   ACTION         GetFirstPC                     
  21563   CPDOWNSP       -8, 4                          
  21571   MOVSP          -4                             
  21577   CONST.S        "Miner"                        
  21586   ACTION         GetStringLength                
  21591   CONST.I        1                              
  21597   LT.II                                         
  21599   CPTOPSP        -4, 4                          
  21607   JZ             21627                          
  21613   CPTOPSP        -4, 4                          
  21621   JMP            21649                          
  21627   CONST.S        "Miner"                        
  21636   CONST.O        0x00000000                     
  21642   ACTION         GetTag                         
  21647   EQUAL.SS                                      
  21649   LOGOR.II                                      
  21651   JZ             22317                          
  21657   CONST.O        0x00000000                     
  21663   ACTION         GetArea                        
  21668   CPTOPSP        -8, 4                          
  21676   ACTION         GetArea                        
  21681   EQUAL.OO                                      
  21683   CPTOPSP        -4, 4                          
  21691   JZ             21711                          
  21697   CPTOPSP        -4, 4                          
  21705   JMP            21725                          
  21711   CONST.I        0                              
  21717   CONST.I        0                              
  21723   EQUAL.II                                      
  21725   LOGOR.II                                      
  21727   JZ             22311                          
  21733   CPTOPSP        -8, 4                          
  21741   ACTION         GetStringLength                
  21746   CONST.I        2                              
  21752   GT.II                                         
  21754   JZ             21787                          
  21760   CPTOPSP        -8, 4                          
  21768   CPTOPSP        -8, 4                          
  21776   ACTION         SendMessageToPC                
  21781   JMP            22305                          
  21787   NOP                                           
  21789   RSADD.S                                       
  21791   RSADD.I                                       
  21793   RSADD.I                                       
  21795   RSADD.I                                       
  21797   RSADD.S                                       
  21799   RSADD.S                                       
  21801   RSADD.I                                       
  21803   RSADD.F                                       
  21805   RSADD.S                                       
  21807   RSADD.I                                       
  21809   RSADD.I                                       
  21811   RSADD.I                                       
  21813   RSADD.I                                       
  21815   RSADD.F                                       
  21817   RSADD.S                                       
  21819   RSADD.I                                       
  21821   RSADD.I                                       
  21823   RSADD.I                                       
  21825   RSADD.I                                       
  21827   RSADD.I                                       
  21829   RSADD.I                                       
  21831   RSADD.S                                       
  21833   RSADD.S                                       
  21835   RSADD.I                                       
  21837   RSADD.F                                       
  21839   RSADD.S                                       
  21841   RSADD.I                                       
  21843   RSADD.I                                       
  21845   RSADD.I                                       
  21847   RSADD.I                                       
  21849   RSADD.F                                       
  21851   RSADD.S                                       
  21853   RSADD.I                                       
  21855   RSADD.I                                       
  21857   RSADD.I                                       
  21859   JSR            19691                          
  21865   CPDOWNSP       -136, 68                       
  21873   MOVSP          -68                            
  21879   CONST.S        "["                            
  21884   RSADD.S                                       
  21886   CPTOPSP        -76, 68                        
  21894   DESTRUCT       68, 0, 4                       
  21902   JSR            22337                          
  21908   ADD.SS                                        
  21910   CONST.S        "]"                            
  21915   ADD.SS                                        
  21917   CONST.O        0x00000000                     
  21923   ACTION         GetTag                         
  21928   ADD.SS                                        
  21930   CONST.S        "(MH:"                         
  21938   ADD.SS                                        
  21940   RSADD.S                                       
  21942   CPTOPSP        -76, 68                        
  21950   DESTRUCT       68, 8, 4                       
  21958   JSR            22337                          
  21964   ADD.SS                                        
  21966   CONST.S        ",HB:"                         
  21974   ADD.SS                                        
  21976   CPDOWNSP       -76, 4                         
  21984   MOVSP          -4                             
  21990   CPTOPSP        -72, 4                         
  21998   RSADD.S                                       
  22000   CPTOPSP        -76, 68                        
  22008   DESTRUCT       68, 4, 4                       
  22016   JSR            22337                          
  22022   ADD.SS                                        
  22024   CONST.S        ",Actns:"                      
  22035   ADD.SS                                        
  22037   CPTOPSP        -72, 68                        
  22045   DESTRUCT       68, 12, 4                      
  22053   ADD.SS                                        
  22055   CONST.S        ",Act:"                        
  22064   ADD.SS                                        
  22066   CONST.S        "sAct"                         
  22074   CONST.O        0x00000000                     
  22080   ACTION         GetLocalString                 
  22085   ADD.SS                                        
  22087   CONST.S        ",CAction:"                    
  22100   ADD.SS                                        
  22102   RSADD.S                                       
  22104   CONST.O        0x00000000                     
  22110   ACTION         GetCurrentAction               
  22115   JSR            22337                          
  22121   ADD.SS                                        
  22123   CPDOWNSP       -76, 4                         
  22131   MOVSP          -4                             
  22137   CPTOPSP        -72, 4                         
  22145   CONST.S        ",DTag:"                       
  22155   ADD.SS                                        
  22157   CPTOPSP        -72, 68                        
  22165   DESTRUCT       68, 16, 4                      
  22173   ADD.SS                                        
  22175   CONST.S        " nNN:"                        
  22184   ADD.SS                                        
  22186   CPTOPSP        -72, 68                        
  22194   DESTRUCT       68, 60, 4                      
  22202   ACTION         IntToString                    
  22207   ADD.SS                                        
  22209   CONST.S        " fDist:"                      
  22220   ADD.SS                                        
  22222   CONST.I        9                              
  22228   CONST.I        18                             
  22234   CPTOPSP        -80, 68                        
  22242   DESTRUCT       68, 48, 4                      
  22250   ACTION         FloatToString                  
  22255   ADD.SS                                        
  22257   CONST.S        ")"                            
  22262   ADD.SS                                        
  22264   CPDOWNSP       -76, 4                         
  22272   MOVSP          -4                             
  22278   CPTOPSP        -72, 4                         
  22286   CPTOPSP        -80, 4                         
  22294   ACTION         SendMessageToPC                
  22299   MOVSP          -72                            
  22305   JMP            22311                          
  22311   JMP            22317                          
  22317   MOVSP          -4                             
  22323   JMP            22329                          
  22329   MOVSP          -4                             
  22335   RET                                           
  22337   CPTOPSP        -4, 4                          
  22345   ACTION         IntToString                    
  22350   CPDOWNSP       -12, 4                         
  22358   MOVSP          -4                             
  22364   JMP            22376                          
  22370   MOVSP          -4                             
  22376   MOVSP          -4                             
  22382   RET                                           
  22384   RSADD.S                                       
  22386   CPTOPSP        -8, 4                          
  22394   CPDOWNSP       -8, 4                          
  22402   MOVSP          -4                             
  22408   CPTOPSP        -4, 4                          
  22416   ACTION         GetStringLength                
  22421   CONST.I        1                              
  22427   SUB.II                                        
  22429   CPTOPSP        -8, 4                          
  22437   ACTION         GetStringRight                 
  22442   CPDOWNSP       -8, 4                          
  22450   MOVSP          -4                             
  22456   RSADD.S                                       
  22458   RSADD.S                                       
  22460   CPTOPSP        -12, 4                         
  22468   JSR            22793                          
  22474   CPDOWNSP       -8, 4                          
  22482   MOVSP          -4                             
  22488   RSADD.S                                       
  22490   CPTOPSP        -8, 4                          
  22498   CPTOPSP        -16, 4                         
  22506   JSR            20668                          
  22512   CPDOWNSP       -12, 4                         
  22520   MOVSP          -4                             
  22526   CONST.I        1                              
  22532   CPTOPSP        -12, 4                         
  22540   ACTION         GetStringLeft                  
  22545   CONST.S        "/"                            
  22550   EQUAL.SS                                      
  22552   JZ             22612                          
  22558   CPTOPSP        -8, 4                          
  22566   ACTION         GetStringLength                
  22571   CONST.I        1                              
  22577   SUB.II                                        
  22579   CPTOPSP        -12, 4                         
  22587   ACTION         GetStringRight                 
  22592   CPDOWNSP       -12, 4                         
  22600   MOVSP          -4                             
  22606   JMP            22612                          
  22612   CONST.S        "npcactdll"                    
  22625   CPTOPSP        -8, 4                          
  22633   ADD.SS                                        
  22635   CPDOWNSP       -8, 4                          
  22643   MOVSP          -4                             
  22649   CPTOPSP        -8, 4                          
  22657   CONST.S        "sLIBParm"                     
  22669   CONST.O        0x00000000                     
  22675   ACTION         SetLocalString                 
  22680   CONST.S        "[LIB CALL]"                   
  22694   CONST.O        0x00000000                     
  22700   ACTION         GetTag                         
  22705   ADD.SS                                        
  22707   CONST.S        " LIB=\'"                      
  22717   ADD.SS                                        
  22719   CPTOPSP        -8, 4                          
  22727   ADD.SS                                        
  22729   CONST.S        "\'  PARMS:"                   
  22742   ADD.SS                                        
  22744   CPTOPSP        -12, 4                         
  22752   ADD.SS                                        
  22754   JSR            21544                          
  22760   CONST.O        0x00000000                     
  22766   CPTOPSP        -8, 4                          
  22774   ACTION         ExecuteScript                  
  22779   MOVSP          -8                             
  22785   MOVSP          -4                             
  22791   RET                                           
  22793   RSADD.S                                       
  22795   CONST.S        ""                             
  22799   CPDOWNSP       -8, 4                          
  22807   MOVSP          -4                             
  22813   RSADD.S                                       
  22815   CPTOPSP        -12, 4                         
  22823   CPDOWNSP       -8, 4                          
  22831   MOVSP          -4                             
  22837   CPTOPSP        -4, 4                          
  22845   ACTION         GetStringLength                
  22850   CONST.I        0                              
  22856   GT.II                                         
  22858   CPTOPSP        -4, 4                          
  22866   JZ             22900                          
  22872   CONST.I        1                              
  22878   CPTOPSP        -12, 4                         
  22886   ACTION         GetStringLeft                  
  22891   CONST.S        "/"                            
  22896   NEQUAL.SS                                     
  22898   LOGAND.II                                     
  22900   JZ             23003                          
  22906   CPTOPSP        -8, 4                          
  22914   CONST.I        1                              
  22920   CPTOPSP        -12, 4                         
  22928   ACTION         GetStringLeft                  
  22933   ADD.SS                                        
  22935   CPDOWNSP       -12, 4                         
  22943   MOVSP          -4                             
  22949   CPTOPSP        -4, 4                          
  22957   ACTION         GetStringLength                
  22962   CONST.I        1                              
  22968   SUB.II                                        
  22970   CPTOPSP        -8, 4                          
  22978   ACTION         GetStringRight                 
  22983   CPDOWNSP       -8, 4                          
  22991   MOVSP          -4                             
  22997   JMP            22837                          
  23003   CPTOPSP        -8, 4                          
  23011   CPDOWNSP       -20, 4                         
  23019   MOVSP          -12                            
  23025   JMP            23043                          
  23031   MOVSP          -4                             
  23037   MOVSP          -8                             
  23043   MOVSP          -4                             
  23049   RET                                           
  23051   RSADD.I                                       
  23053   CONST.I        1                              
  23059   CPDOWNSP       -8, 4                          
  23067   MOVSP          -4                             
  23073   RSADD.O                                       
  23075   RSADD.O                                       
  23077   CONST.F        5                              
  23083   CPTOPSP        -16, 4                         
  23091   CONST.O        0x00000000                     
  23097   CONST.S        "(Chair|Couch|S"..61           
  23162   CONST.I        64                             
  23168   JSR            23460                          
  23174   CPDOWNSP       -8, 4                          
  23182   MOVSP          -4                             
  23188   CPTOPSP        -4, 4                          
  23196   CONST.O        0x00000001                     
  23202   NEQUAL.OO                                     
  23204   CPTOPSP        -4, 4                          
  23212   JZ             23241                          
  23218   CPTOPSP        -8, 4                          
  23226   ACTION         GetSittingCreature             
  23231   CONST.O        0x00000001                     
  23237   NEQUAL.OO                                     
  23239   LOGAND.II                                     
  23241   JZ             23386                          
  23247   CPTOPSP        -8, 4                          
  23255   INCSP.I        -12                            
  23261   MOVSP          -4                             
  23267   RSADD.O                                       
  23269   CONST.F        5                              
  23275   CPTOPSP        -16, 4                         
  23283   CONST.O        0x00000000                     
  23289   CONST.S        "(Chair|Couch|S"..61           
  23354   CONST.I        64                             
  23360   JSR            23460                          
  23366   CPDOWNSP       -8, 4                          
  23374   MOVSP          -4                             
  23380   JMP            23188                          
  23386   CPTOPSP        -4, 4                          
  23394   CONST.O        0x00000001                     
  23400   NEQUAL.OO                                     
  23402   JZ             23452                          
  23408   CONST.F        1                              
  23414   CONST.I        0                              
  23420   CPTOPSP        -12, 4                         
  23428   ACTION         ActionMoveToObject             
  23433   CPTOPSP        -4, 4                          
  23441   ACTION         ActionSit                      
  23446   JMP            23452                          
  23452   MOVSP          -8                             
  23458   RET                                           
  23460   RSADD.I                                       
  23462   CONST.I        1                              
  23468   CPDOWNSP       -8, 4                          
  23476   MOVSP          -4                             
  23482   RSADD.I                                       
  23484   CONST.I        0                              
  23490   CPDOWNSP       -8, 4                          
  23498   MOVSP          -4                             
  23504   RSADD.I                                       
  23506   CONST.I        0                              
  23512   CPDOWNSP       -8, 4                          
  23520   MOVSP          -4                             
  23526   RSADD.F                                       
  23528   RSADD.O                                       
  23530   CPTOPSP        -20, 4                         
  23538   CPTOPSP        -36, 4                         
  23546   CPTOPSP        -32, 4                         
  23554   ACTION         GetNearestObject               
  23559   CPDOWNSP       -8, 4                          
  23567   MOVSP          -4                             
  23573   CPTOPSP        -4, 4                          
  23581   CONST.O        0x00000001                     
  23587   NEQUAL.OO                                     
  23589   CPTOPSP        -4, 4                          
  23597   JZ             23621                          
  23603   CPTOPSP        -24, 4                         
  23611   CONST.I        20                             
  23617   LEQ.II                                        
  23619   LOGAND.II                                     
  23621   CPTOPSP        -4, 4                          
  23629   JZ             23647                          
  23635   CPTOPSP        -16, 4                         
  23643   NOT.I                                         
  23645   LOGAND.II                                     
  23647   JZ             24179                          
  23653   CONST.I        0                              
  23659   JZ             23782                          
  23665   CONST.S        "Test #:"                      
  23676   CPTOPSP        -24, 4                         
  23684   ACTION         IntToString                    
  23689   ADD.SS                                        
  23691   CONST.S        " is \'"                       
  23700   ADD.SS                                        
  23702   CPTOPSP        -8, 4                          
  23710   ACTION         GetTag                         
  23715   ADD.SS                                        
  23717   CONST.S        "\' dist="                     
  23728   ADD.SS                                        
  23730   CONST.I        9                              
  23736   CONST.I        18                             
  23742   CPTOPSP        -44, 4                         
  23750   CPTOPSP        -20, 4                         
  23758   ACTION         GetDistanceBetween             
  23763   ACTION         FloatToString                  
  23768   ADD.SS                                        
  23770   JSR            21544                          
  23776   JMP            23782                          
  23782   CPTOPSP        -4, 4                          
  23790   ACTION         GetTag                         
  23795   CPTOPSP        -32, 4                         
  23803   ACTION         TestStringAgainstPattern       
  23808   JZ             24088                          
  23814   CPTOPSP        -40, 4                         
  23822   CONST.F        0                              
  23828   NEQUAL.FF                                     
  23830   JZ             24010                          
  23836   CPTOPSP        -32, 4                         
  23844   CPTOPSP        -8, 4                          
  23852   ACTION         GetDistanceBetween             
  23857   CPDOWNSP       -12, 4                         
  23865   MOVSP          -4                             
  23871   CPTOPSP        -8, 4                          
  23879   CPTOPSP        -44, 4                         
  23887   LEQ.FF                                        
  23889   JZ             24004                          
  23895   CONST.I        0                              
  23901   JZ             23928                          
  23907   CONST.S        "MATCH"                        
  23916   JSR            21544                          
  23922   JMP            23928                          
  23928   CPTOPSP        -16, 4                         
  23936   INCSP.I        -20                            
  23942   MOVSP          -4                             
  23948   CPTOPSP        -16, 4                         
  23956   CPTOPSP        -40, 4                         
  23964   EQUAL.II                                      
  23966   JZ             23998                          
  23972   CONST.I        1                              
  23978   CPDOWNSP       -16, 4                         
  23986   MOVSP          -4                             
  23992   JMP            23998                          
  23998   JMP            24004                          
  24004   JMP            24082                          
  24010   NOP                                           
  24012   CPTOPSP        -16, 4                         
  24020   INCSP.I        -20                            
  24026   MOVSP          -4                             
  24032   CPTOPSP        -16, 4                         
  24040   CPTOPSP        -40, 4                         
  24048   EQUAL.II                                      
  24050   JZ             24082                          
  24056   CONST.I        1                              
  24062   CPDOWNSP       -16, 4                         
  24070   MOVSP          -4                             
  24076   JMP            24082                          
  24082   JMP            24088                          
  24088   CPTOPSP        -12, 4                         
  24096   NOT.I                                         
  24098   JZ             24173                          
  24104   CPTOPSP        -20, 4                         
  24112   INCSP.I        -24                            
  24118   MOVSP          -4                             
  24124   CPTOPSP        -20, 4                         
  24132   CPTOPSP        -36, 4                         
  24140   CPTOPSP        -32, 4                         
  24148   ACTION         GetNearestObject               
  24153   CPDOWNSP       -8, 4                          
  24161   MOVSP          -4                             
  24167   JMP            24173                          
  24173   JMP            23573                          
  24179   CPTOPSP        -12, 4                         
  24187   JZ             24233                          
  24193   CPTOPSP        -4, 4                          
  24201   CPDOWNSP       -48, 4                         
  24209   MOVSP          -24                            
  24215   JMP            24271                          
  24221   MOVSP          -4                             
  24227   JMP            24233                          
  24233   CONST.O        0x00000001                     
  24239   CPDOWNSP       -48, 4                         
  24247   MOVSP          -24                            
  24253   JMP            24271                          
  24259   MOVSP          -4                             
  24265   MOVSP          -20                            
  24271   MOVSP          -20                            
  24277   RET                                           
  24279   RSADD.I                                       
  24281   CONST.I        1                              
  24287   CPDOWNSP       -8, 4                          
  24295   MOVSP          -4                             
  24301   RSADD.I                                       
  24303   CONST.I        0                              
  24309   CPDOWNSP       -8, 4                          
  24317   MOVSP          -4                             
  24323   CONST.I        0                              
  24329   JZ             24368                          
  24335   CONST.O        0x00000000                     
  24341   ACTION         GetTag                         
  24346   CONST.S        " USE"                         
  24354   ADD.SS                                        
  24356   JSR            21544                          
  24362   JMP            24368                          
  24368   RSADD.O                                       
  24370   RSADD.O                                       
  24372   CONST.F        8                              
  24378   CPTOPSP        -20, 4                         
  24386   CONST.O        0x00000000                     
  24392   CONST.S        "**"                           
  24398   CONST.I        64                             
  24404   JSR            23460                          
  24410   CPDOWNSP       -8, 4                          
  24418   MOVSP          -4                             
  24424   CPTOPSP        -4, 4                          
  24432   CONST.O        0x00000001                     
  24438   NEQUAL.OO                                     
  24440   CPTOPSP        -4, 4                          
  24448   JZ             24466                          
  24454   CPTOPSP        -12, 4                         
  24462   NOT.I                                         
  24464   LOGAND.II                                     
  24466   JZ             24691                          
  24472   CONST.I        0                              
  24478   JZ             24556                          
  24484   CONST.S        "  #"                          
  24491   CPTOPSP        -16, 4                         
  24499   ACTION         IntToString                    
  24504   ADD.SS                                        
  24506   CONST.S        " PLACEABLE:"                  
  24521   ADD.SS                                        
  24523   CONST.I        0                              
  24529   CPTOPSP        -12, 4                         
  24537   ACTION         GetName                        
  24542   ADD.SS                                        
  24544   JSR            21544                          
  24550   JMP            24556                          
  24556   CPTOPSP        -4, 4                          
  24564   ACTION         GetUseableFlag                 
  24569   CONST.I        1                              
  24575   EQUAL.II                                      
  24577   JZ             24609                          
  24583   CONST.I        1                              
  24589   CPDOWNSP       -12, 4                         
  24597   MOVSP          -4                             
  24603   JMP            24685                          
  24609   NOP                                           
  24611   CPTOPSP        -12, 4                         
  24619   INCSP.I        -16                            
  24625   MOVSP          -4                             
  24631   RSADD.O                                       
  24633   CONST.F        8                              
  24639   CPTOPSP        -20, 4                         
  24647   CONST.O        0x00000000                     
  24653   CONST.S        "**"                           
  24659   CONST.I        64                             
  24665   JSR            23460                          
  24671   CPDOWNSP       -8, 4                          
  24679   MOVSP          -4                             
  24685   JMP            24424                          
  24691   CPTOPSP        -4, 4                          
  24699   CONST.O        0x00000001                     
  24705   NEQUAL.OO                                     
  24707   JZ             24821                          
  24713   CONST.F        1                              
  24719   CONST.I        0                              
  24725   CPTOPSP        -12, 4                         
  24733   ACTION         ActionMoveToObject             
  24738   STORESTATE.E0  60, 12                         
  24748   JMP            24774                          
  24754   CPTOPSP        -4, 4                          
  24762   ACTION         GetPosition                    
  24767   ACTION         SetFacingPoint                 
  24772   RET                                           
  24774   ACTION         ActionDoCommand                
  24779   CONST.F        3                              
  24785   CONST.F        1                              
  24791   CONST.I        13                             
  24797   ACTION         ActionPlayAnimation            
  24802   CPTOPSP        -4, 4                          
  24810   ACTION         ActionInteractObject           
  24815   JMP            24821                          
  24821   MOVSP          -12                            
  24827   RET                                           
  24829   RSADD.I                                       
  24831   CPTOPSP        -8, 4                          
  24839   CPDOWNSP       -8, 4                          
  24847   MOVSP          -4                             
  24853   CPTOPSP        -4, 4                          
  24861   CONST.I        0                              
  24867   EQUAL.II                                      
  24869   JZ             24906                          
  24875   CONST.I        1                              
  24881   ACTION         d4                             
  24886   CPDOWNSP       -8, 4                          
  24894   MOVSP          -4                             
  24900   JMP            24906                          
  24906   RSADD.I                                       
  24908   CONST.I        1                              
  24914   CPDOWNSP       -8, 4                          
  24922   MOVSP          -4                             
  24928   RSADD.I                                       
  24930   CONST.I        0                              
  24936   CPDOWNSP       -8, 4                          
  24944   MOVSP          -4                             
  24950   RSADD.I                                       
  24952   CONST.I        8                              
  24958   CPDOWNSP       -8, 4                          
  24966   MOVSP          -4                             
  24972   CPTOPSP        -16, 4                         
  24980   CONST.I        2                              
  24986   EQUAL.II                                      
  24988   JZ             25020                          
  24994   CONST.I        10                             
  25000   CPDOWNSP       -8, 4                          
  25008   MOVSP          -4                             
  25014   JMP            25120                          
  25020   NOP                                           
  25022   CPTOPSP        -16, 4                         
  25030   CONST.I        3                              
  25036   EQUAL.II                                      
  25038   JZ             25070                          
  25044   CONST.I        9                              
  25050   CPDOWNSP       -8, 4                          
  25058   MOVSP          -4                             
  25064   JMP            25120                          
  25070   NOP                                           
  25072   CPTOPSP        -16, 4                         
  25080   CONST.I        4                              
  25086   EQUAL.II                                      
  25088   JZ             25120                          
  25094   CONST.I        11                             
  25100   CPDOWNSP       -8, 4                          
  25108   MOVSP          -4                             
  25114   JMP            25120                          
  25120   RSADD.O                                       
  25122   RSADD.I                                       
  25124   CONST.S        "nNN"                          
  25131   CONST.O        0x00000000                     
  25137   ACTION         GetLocalInt                    
  25142   CPDOWNSP       -8, 4                          
  25150   MOVSP          -4                             
  25156   RSADD.O                                       
  25158   CONST.F        15                             
  25164   CPTOPSP        -28, 4                         
  25172   CONST.O        0x00000000                     
  25178   CONST.S        "**"                           
  25184   CONST.I        1                              
  25190   JSR            23460                          
  25196   CPDOWNSP       -12, 4                         
  25204   MOVSP          -4                             
  25210   CPTOPSP        -8, 4                          
  25218   CONST.O        0x00000001                     
  25224   NEQUAL.OO                                     
  25226   CPTOPSP        -4, 4                          
  25234   JZ             25252                          
  25240   CPTOPSP        -20, 4                         
  25248   NOT.I                                         
  25250   LOGAND.II                                     
  25252   JZ             25468                          
  25258   CPTOPSP        -8, 4                          
  25266   ACTION         GetIsPC                        
  25271   CONST.I        0                              
  25277   EQUAL.II                                      
  25279   CPTOPSP        -4, 4                          
  25287   JZ             25311                          
  25293   CPTOPSP        -8, 4                          
  25301   CONST.I        1                              
  25307   EQUAL.II                                      
  25309   LOGAND.II                                     
  25311   CPTOPSP        -4, 4                          
  25319   JZ             25339                          
  25325   CPTOPSP        -4, 4                          
  25333   JMP            25352                          
  25339   CPTOPSP        -12, 4                         
  25347   ACTION         IsInConversation               
  25352   LOGOR.II                                      
  25354   JZ             25440                          
  25360   CPTOPSP        -20, 4                         
  25368   INCSP.I        -24                            
  25374   MOVSP          -4                             
  25380   RSADD.O                                       
  25382   CONST.F        15                             
  25388   CPTOPSP        -28, 4                         
  25396   CONST.O        0x00000000                     
  25402   CONST.S        "**"                           
  25408   CONST.I        1                              
  25414   JSR            23460                          
  25420   CPDOWNSP       -12, 4                         
  25428   MOVSP          -4                             
  25434   JMP            25462                          
  25440   NOP                                           
  25442   CONST.I        1                              
  25448   CPDOWNSP       -20, 4                         
  25456   MOVSP          -4                             
  25462   JMP            25210                          
  25468   CPTOPSP        -16, 4                         
  25476   CONST.I        1                              
  25482   EQUAL.II                                      
  25484   JZ             25616                          
  25490   CONST.F        1                              
  25496   CONST.I        0                              
  25502   CPTOPSP        -16, 4                         
  25510   ACTION         ActionMoveToObject             
  25515   STORESTATE.E0  60, 28                         
  25525   JMP            25551                          
  25531   CPTOPSP        -8, 4                          
  25539   ACTION         GetPosition                    
  25544   ACTION         SetFacingPoint                 
  25549   RET                                           
  25551   ACTION         ActionDoCommand                
  25556   CONST.F        4                              
  25562   CONST.F        1                              
  25568   CPTOPSP        -20, 4                         
  25576   ACTION         ActionPlayAnimation            
  25581   CONST.I        1                              
  25587   CONST.I        0                              
  25593   CONST.S        ""                             
  25597   CPTOPSP        -20, 4                         
  25605   ACTION         ActionStartConversation        
  25610   JMP            25616                          
  25616   MOVSP          -24                            
  25622   MOVSP          -4                             
  25628   RET                                           
  25630   CONST.I        1                              
  25636   CONST.S        "nGNBSleeping"                 
  25652   CONST.O        0x00000000                     
  25658   ACTION         SetLocalInt                    
  25663   CONST.O        0x00000000                     
  25669   JSR            25739                          
  25675   STORESTATE.E0  60, 0                          
  25685   JMP            25726                          
  25691   CONST.I        0                              
  25697   CONST.S        "nGNBSleeping"                 
  25713   CONST.O        0x00000000                     
  25719   ACTION         SetLocalInt                    
  25724   RET                                           
  25726   CONST.F        115                            
  25732   ACTION         DelayCommand                   
  25737   RET                                           
  25739   CONST.S        "nGNBSleeping"                 
  25755   CPTOPSP        -8, 4                          
  25763   ACTION         GetLocalInt                    
  25768   CONST.I        1                              
  25774   EQUAL.II                                      
  25776   JZ             25957                          
  25782   RSADD.E0                                      
  25784   ACTION         EffectSleep                    
  25789   CPDOWNSP       -8, 4                          
  25797   MOVSP          -4                             
  25803   RSADD.E0                                      
  25805   CONST.I        0                              
  25811   CONST.I        94                             
  25817   ACTION         EffectVisualEffect             
  25822   CPDOWNSP       -8, 4                          
  25830   MOVSP          -4                             
  25836   CONST.F        24                             
  25842   CPTOPSP        -16, 4                         
  25850   CPTOPSP        -16, 4                         
  25858   CONST.I        1                              
  25864   ACTION         ApplyEffectToObject            
  25869   CONST.F        24                             
  25875   CPTOPSP        -16, 4                         
  25883   CPTOPSP        -12, 4                         
  25891   CONST.I        1                              
  25897   ACTION         ApplyEffectToObject            
  25902   STORESTATE.E0  60, 12                         
  25912   JMP            25934                          
  25918   CPTOPSP        -12, 4                         
  25926   JSR            25739                          
  25932   RET                                           
  25934   CONST.F        18                             
  25940   ACTION         DelayCommand                   
  25945   MOVSP          -8                             
  25951   JMP            25957                          
  25957   MOVSP          -4                             
  25963   RET                                           
  25965   CONST.F        130                            
  25971   CONST.F        1                              
  25977   CONST.I        16                             
  25983   ACTION         ActionPlayAnimation            
  25988   RSADD.E0                                      
  25990   CONST.I        0                              
  25996   CONST.I        94                             
  26002   ACTION         EffectVisualEffect             
  26007   CPDOWNSP       -8, 4                          
  26015   MOVSP          -4                             
  26021   CONST.F        120                            
  26027   CONST.O        0x00000000                     
  26033   CPTOPSP        -12, 4                         
  26041   CONST.I        1                              
  26047   ACTION         ApplyEffectToObject            
  26052   MOVSP          -4                             
  26058   RET                                           
  26060   RSADD.I                                       
  26062   CONST.I        0                              
  26068   CPDOWNSP       -8, 4                          
  26076   MOVSP          -4                             
  26082   RSADD.I                                       
  26084   CONST.I        1                              
  26090   CPDOWNSP       -8, 4                          
  26098   MOVSP          -4                             
  26104   RSADD.O                                       
  26106   RSADD.O                                       
  26108   CONST.F        8                              
  26114   CPTOPSP        -16, 4                         
  26122   CONST.O        0x00000000                     
  26128   CONST.S        "**"                           
  26134   CONST.I        2                              
  26140   JSR            23460                          
  26146   CPDOWNSP       -8, 4                          
  26154   MOVSP          -4                             
  26160   CPTOPSP        -4, 4                          
  26168   CONST.O        0x00000001                     
  26174   NEQUAL.OO                                     
  26176   CPTOPSP        -4, 4                          
  26184   JZ             26202                          
  26190   CPTOPSP        -16, 4                         
  26198   NOT.I                                         
  26200   LOGAND.II                                     
  26202   JZ             26343                          
  26208   CPTOPSP        -4, 4                          
  26216   ACTION         GetPlotFlag                    
  26221   CONST.I        0                              
  26227   EQUAL.II                                      
  26229   JZ             26261                          
  26235   CONST.I        1                              
  26241   CPDOWNSP       -16, 4                         
  26249   MOVSP          -4                             
  26255   JMP            26337                          
  26261   NOP                                           
  26263   CPTOPSP        -8, 4                          
  26271   INCSP.I        -12                            
  26277   MOVSP          -4                             
  26283   RSADD.O                                       
  26285   CONST.F        8                              
  26291   CPTOPSP        -16, 4                         
  26299   CONST.O        0x00000000                     
  26305   CONST.S        "**"                           
  26311   CONST.I        2                              
  26317   JSR            23460                          
  26323   CPDOWNSP       -8, 4                          
  26331   MOVSP          -4                             
  26337   JMP            26160                          
  26343   CPTOPSP        -12, 4                         
  26351   JZ             26418                          
  26357   CPTOPSP        -4, 4                          
  26365   ACTION         ActionPickUpItem               
  26370   STORESTATE.E0  60, 12                         
  26380   JMP            26407                          
  26386   CONST.F        0                              
  26392   CPTOPSP        -8, 4                          
  26400   ACTION         DestroyObject                  
  26405   RET                                           
  26407   ACTION         ActionDoCommand                
  26412   JMP            26418                          
  26418   MOVSP          -12                            
  26424   RET                                           
  26426   RSADD.O                                       
  26428   RSADD.I                                       
  26430   CONST.I        1                              
  26436   CPDOWNSP       -8, 4                          
  26444   MOVSP          -4                             
  26450   RSADD.O                                       
  26452   CONST.F        8                              
  26458   CPTOPSP        -12, 4                         
  26466   CONST.O        0x00000000                     
  26472   CONST.S        "**"                           
  26478   CONST.I        8                              
  26484   JSR            23460                          
  26490   CPDOWNSP       -12, 4                         
  26498   MOVSP          -4                             
  26504   CPTOPSP        -8, 4                          
  26512   CONST.O        0x00000001                     
  26518   NEQUAL.OO                                     
  26520   JZ             26698                          
  26526   CPTOPSP        -8, 4                          
  26534   ACTION         GetIsOpen                      
  26539   JZ             26618                          
  26545   CONST.F        1.5                            
  26551   CONST.F        1                              
  26557   CONST.I        13                             
  26563   ACTION         ActionPlayAnimation            
  26568   STORESTATE.E0  60, 8                          
  26578   JMP            26599                          
  26584   CPTOPSP        -8, 4                          
  26592   ACTION         ActionCloseDoor                
  26597   RET                                           
  26599   CPTOPSP        -8, 4                          
  26607   ACTION         AssignCommand                  
  26612   JMP            26618                          
  26618   CPTOPSP        -4, 4                          
  26626   INCSP.I        -8                             
  26632   MOVSP          -4                             
  26638   RSADD.O                                       
  26640   CONST.F        8                              
  26646   CPTOPSP        -12, 4                         
  26654   CONST.O        0x00000000                     
  26660   CONST.S        "**"                           
  26666   CONST.I        8                              
  26672   JSR            23460                          
  26678   CPDOWNSP       -12, 4                         
  26686   MOVSP          -4                             
  26692   JMP            26504                          
  26698   MOVSP          -8                             
  26704   RET                                           
  26706   RSADD.O                                       
  26708   RSADD.I                                       
  26710   CONST.I        1                              
  26716   CPDOWNSP       -8, 4                          
  26724   MOVSP          -4                             
  26730   RSADD.I                                       
  26732   CONST.I        0                              
  26738   CPDOWNSP       -8, 4                          
  26746   MOVSP          -4                             
  26752   RSADD.O                                       
  26754   CONST.F        8                              
  26760   CPTOPSP        -16, 4                         
  26768   CONST.O        0x00000000                     
  26774   CONST.S        "**"                           
  26780   CONST.I        64                             
  26786   JSR            23460                          
  26792   CPDOWNSP       -16, 4                         
  26800   MOVSP          -4                             
  26806   CPTOPSP        -12, 4                         
  26814   CONST.O        0x00000001                     
  26820   NEQUAL.OO                                     
  26822   CPTOPSP        -4, 4                          
  26830   JZ             26848                          
  26836   CPTOPSP        -8, 4                          
  26844   NOT.I                                         
  26846   LOGAND.II                                     
  26848   JZ             26981                          
  26854   CPTOPSP        -12, 4                         
  26862   ACTION         GetIsOpen                      
  26867   JZ             26899                          
  26873   CONST.I        1                              
  26879   CPDOWNSP       -8, 4                          
  26887   MOVSP          -4                             
  26893   JMP            26975                          
  26899   NOP                                           
  26901   CPTOPSP        -8, 4                          
  26909   INCSP.I        -12                            
  26915   MOVSP          -4                             
  26921   RSADD.O                                       
  26923   CONST.F        8                              
  26929   CPTOPSP        -16, 4                         
  26937   CONST.O        0x00000000                     
  26943   CONST.S        "**"                           
  26949   CONST.I        64                             
  26955   JSR            23460                          
  26961   CPDOWNSP       -16, 4                         
  26969   MOVSP          -4                             
  26975   JMP            26806                          
  26981   CPTOPSP        -4, 4                          
  26989   JZ             27151                          
  26995   CONST.F        1                              
  27001   CONST.I        0                              
  27007   CPTOPSP        -20, 4                         
  27015   ACTION         ActionMoveToObject             
  27020   STORESTATE.E0  60, 12                         
  27030   JMP            27061                          
  27036   CONST.F        1.5                            
  27042   CONST.F        1                              
  27048   CONST.I        13                             
  27054   ACTION         ActionPlayAnimation            
  27059   RET                                           
  27061   CONST.F        1                              
  27067   ACTION         DelayCommand                   
  27072   STORESTATE.E0  60, 12                         
  27082   JMP            27134                          
  27088   STORESTATE.E0  60, 12                         
  27098   JMP            27119                          
  27104   CPTOPSP        -12, 4                         
  27112   ACTION         ActionCloseDoor                
  27117   RET                                           
  27119   CPTOPSP        -12, 4                         
  27127   ACTION         AssignCommand                  
  27132   RET                                           
  27134   CONST.F        2.5                            
  27140   ACTION         DelayCommand                   
  27145   JMP            27151                          
  27151   MOVSP          -12                            
  27157   RET                                           
  27159   RSADD.O                                       
  27161   RSADD.I                                       
  27163   CONST.I        1                              
  27169   CPDOWNSP       -8, 4                          
  27177   MOVSP          -4                             
  27183   CONST.O        0x00000000                     
  27189   CONST.I        13                             
  27195   ACTION         GetHasSkill                    
  27200   CONST.I        0                              
  27206   NEQUAL.II                                     
  27208   JZ             27628                          
  27214   CPTOPSP        -4, 4                          
  27222   CONST.I        10                             
  27228   LT.II                                         
  27230   JZ             27468                          
  27236   RSADD.O                                       
  27238   CONST.F        10                             
  27244   CPTOPSP        -12, 4                         
  27252   CONST.O        0x00000000                     
  27258   CONST.S        "**"                           
  27264   CONST.I        1                              
  27270   JSR            23460                          
  27276   CPDOWNSP       -12, 4                         
  27284   MOVSP          -4                             
  27290   CPTOPSP        -8, 4                          
  27298   CONST.O        0x00000001                     
  27304   NEQUAL.OO                                     
  27306   JZ             27414                          
  27312   CPTOPSP        -8, 4                          
  27320   ACTION         GetIsPC                        
  27325   CPTOPSP        -4, 4                          
  27333   JZ             27353                          
  27339   CPTOPSP        -4, 4                          
  27347   JMP            27374                          
  27353   CONST.O        0x00000000                     
  27359   CPTOPSP        -16, 4                         
  27367   ACTION         GetFactionEqual                
  27372   NOT.I                                         
  27374   LOGOR.II                                      
  27376   JZ             27408                          
  27382   CONST.I        12                             
  27388   CPDOWNSP       -8, 4                          
  27396   MOVSP          -4                             
  27402   JMP            27408                          
  27408   JMP            27414                          
  27414   CPTOPSP        -4, 4                          
  27422   CONST.I        12                             
  27428   NEQUAL.II                                     
  27430   JZ             27462                          
  27436   CPTOPSP        -4, 4                          
  27444   INCSP.I        -8                             
  27450   MOVSP          -4                             
  27456   JMP            27462                          
  27462   JMP            27214                          
  27468   CPTOPSP        -4, 4                          
  27476   CONST.I        12                             
  27482   EQUAL.II                                      
  27484   JZ             27622                          
  27490   CONST.O        0x00000000                     
  27496   CONST.I        5                              
  27502   ACTION         GetHasSkill                    
  27507   JZ             27548                          
  27513   CONST.O        0x00000001                     
  27519   CONST.I        0                              
  27525   CONST.O        0x00000000                     
  27531   CONST.I        5                              
  27537   ACTION         ActionUseSkill                 
  27542   JMP            27548                          
  27548   CONST.F        30                             
  27554   CONST.F        0.5                            
  27560   CONST.I        0                              
  27566   CPTOPSP        -20, 4                         
  27574   ACTION         ActionForceMoveToObject        
  27579   STORESTATE.E0  60, 8                          
  27589   JMP            27611                          
  27595   CPTOPSP        -8, 4                          
  27603   JSR            27636                          
  27609   RET                                           
  27611   ACTION         ActionDoCommand                
  27616   JMP            27622                          
  27622   JMP            27628                          
  27628   MOVSP          -8                             
  27634   RET                                           
  27636   RSADD.F                                       
  27638   CONST.O        0x00000000                     
  27644   CPTOPSP        -12, 4                         
  27652   ACTION         GetDistanceBetween             
  27657   CPDOWNSP       -8, 4                          
  27665   MOVSP          -4                             
  27671   CPTOPSP        -4, 4                          
  27679   CONST.F        3                              
  27685   LT.FF                                         
  27687   CPTOPSP        -4, 4                          
  27695   JZ             27719                          
  27701   CPTOPSP        -8, 4                          
  27709   CONST.F        0                              
  27715   NEQUAL.FF                                     
  27717   LOGAND.II                                     
  27719   JZ             28625                          
  27725   RSADD.I                                       
  27727   CONST.I        1                              
  27733   ACTION         d20                            
  27738   CONST.I        0                              
  27744   CONST.O        0x00000000                     
  27750   CONST.I        13                             
  27756   ACTION         GetSkillRank                   
  27761   ADD.II                                        
  27763   CONST.I        1                              
  27769   ACTION         d20                            
  27774   CONST.I        0                              
  27780   CPTOPSP        -24, 4                         
  27788   CONST.I        17                             
  27794   ACTION         GetSkillRank                   
  27799   ADD.II                                        
  27801   SUB.II                                        
  27803   CPDOWNSP       -8, 4                          
  27811   MOVSP          -4                             
  27817   CPTOPSP        -4, 4                          
  27825   CONST.I        0                              
  27831   GT.II                                         
  27833   JZ             28000                          
  27839   CONST.I        0                              
  27845   CPTOPSP        -16, 4                         
  27853   CONST.I        20                             
  27859   ACTION         Random                         
  27864   CONST.I        1                              
  27870   ADD.II                                        
  27872   ACTION         TakeGoldFromCreature           
  27877   CPTOPSP        -12, 4                         
  27885   ACTION         GetIsPC                        
  27890   JZ             27969                          
  27896   STORESTATE.E0  60, 12                         
  27906   JMP            27952                          
  27912   CONST.S        "You have been "..21           
  27937   CPTOPSP        -16, 4                         
  27945   ACTION         SendMessageToPC                
  27950   RET                                           
  27952   CONST.F        60                             
  27958   ACTION         DelayCommand                   
  27963   JMP            27969                          
  27969   CONST.F        20                             
  27975   CONST.I        0                              
  27981   CPTOPSP        -20, 4                         
  27989   ACTION         ActionMoveAwayFromObject       
  27994   JMP            28613                          
  28000   NOP                                           
  28002   CPTOPSP        -4, 4                          
  28010   CONST.I        2                              
  28016   NEG.I                                         
  28018   LT.II                                         
  28020   JZ             28613                          
  28026   CPTOPSP        -12, 4                         
  28034   ACTION         GetIsPC                        
  28039   JZ             28118                          
  28045   CONST.I        0                              
  28051   CONST.O        0x00000000                     
  28057   ACTION         GetName                        
  28062   CONST.S        " attempted to "..31           
  28097   ADD.SS                                        
  28099   CPTOPSP        -16, 4                         
  28107   ACTION         SendMessageToPC                
  28112   JMP            28607                          
  28118   NOP                                           
  28120   CONST.F        20                             
  28126   CONST.I        1                              
  28132   CPTOPSP        -20, 4                         
  28140   ACTION         ActionMoveAwayFromObject       
  28145   RSADD.S                                       
  28147   CONST.S        "That\'s right r"..36          
  28187   CPDOWNSP       -8, 4                          
  28195   MOVSP          -4                             
  28201   CONST.I        4                              
  28207   ACTION         Random                         
  28212   CPTOPSP        -4, 4                          
  28220   CONST.I        0                              
  28226   EQUAL.II                                      
  28228   JNZ            28284                          
  28234   CPTOPSP        -4, 4                          
  28242   CONST.I        1                              
  28248   EQUAL.II                                      
  28250   JNZ            28347                          
  28256   CPTOPSP        -4, 4                          
  28264   CONST.I        2                              
  28270   EQUAL.II                                      
  28272   JNZ            28409                          
  28278   JMP            28485                          
  28284   CONST.S        "You thief!! Ne"..39           
  28327   CPDOWNSP       -12, 4                         
  28335   MOVSP          -4                             
  28341   JMP            28491                          
  28347   CONST.S        "Stop! That thi"..38           
  28389   CPDOWNSP       -12, 4                         
  28397   MOVSP          -4                             
  28403   JMP            28491                          
  28409   CONST.S        "You highway ro"..58           
  28471   CPDOWNSP       -12, 4                         
  28479   MOVSP          -4                             
  28485   JMP            28491                          
  28491   MOVSP          -4                             
  28497   STORESTATE.E0  60, 16                         
  28507   JMP            28538                          
  28513   CONST.F        2                              
  28519   CONST.F        1                              
  28525   CONST.I        10                             
  28531   ACTION         ActionPlayAnimation            
  28536   RET                                           
  28538   CPTOPSP        -16, 4                         
  28546   ACTION         AssignCommand                  
  28551   STORESTATE.E0  60, 16                         
  28561   JMP            28588                          
  28567   CONST.I        0                              
  28573   CPTOPSP        -8, 4                          
  28581   ACTION         ActionSpeakString              
  28586   RET                                           
  28588   CPTOPSP        -16, 4                         
  28596   ACTION         AssignCommand                  
  28601   MOVSP          -4                             
  28607   JMP            28613                          
  28613   MOVSP          -4                             
  28619   JMP            28625                          
  28625   MOVSP          -4                             
  28631   MOVSP          -4                             
  28637   RET                                           
  28639   RSADD.I                                       
  28641   CONST.I        5                              
  28647   ACTION         Random                         
  28652   CONST.I        1                              
  28658   ADD.II                                        
  28660   CPDOWNSP       -8, 4                          
  28668   MOVSP          -4                             
  28674   RSADD.O                                       
  28676   RSADD.S                                       
  28678   RSADD.S                                       
  28680   CONST.S        "INN_"                         
  28688   CPDOWNSP       -8, 4                          
  28696   MOVSP          -4                             
  28702   RSADD.I                                       
  28704   CPTOPSP        -20, 4                         
  28712   CPTOPSP        -4, 4                          
  28720   CONST.I        1                              
  28726   EQUAL.II                                      
  28728   JNZ            28828                          
  28734   CPTOPSP        -4, 4                          
  28742   CONST.I        2                              
  28748   EQUAL.II                                      
  28750   JNZ            28871                          
  28756   CPTOPSP        -4, 4                          
  28764   CONST.I        3                              
  28770   EQUAL.II                                      
  28772   JNZ            28908                          
  28778   CPTOPSP        -4, 4                          
  28786   CONST.I        4                              
  28792   EQUAL.II                                      
  28794   JNZ            28947                          
  28800   CPTOPSP        -4, 4                          
  28808   CONST.I        5                              
  28814   EQUAL.II                                      
  28816   JNZ            28988                          
  28822   JMP            28988                          
  28828   CPTOPSP        -12, 4                         
  28836   CONST.S        "BARTENDER"                    
  28849   ADD.SS                                        
  28851   CPDOWNSP       -16, 4                         
  28859   MOVSP          -4                             
  28865   JMP            29027                          
  28871   CPTOPSP        -12, 4                         
  28879   CONST.S        "BAR"                          
  28886   ADD.SS                                        
  28888   CPDOWNSP       -16, 4                         
  28896   MOVSP          -4                             
  28902   JMP            29027                          
  28908   CPTOPSP        -12, 4                         
  28916   CONST.S        "TABLE"                        
  28925   ADD.SS                                        
  28927   CPDOWNSP       -16, 4                         
  28935   MOVSP          -4                             
  28941   JMP            29027                          
  28947   CPTOPSP        -12, 4                         
  28955   CONST.S        "BARMAID"                      
  28966   ADD.SS                                        
  28968   CPDOWNSP       -16, 4                         
  28976   MOVSP          -4                             
  28982   JMP            29027                          
  28988   CPTOPSP        -12, 4                         
  28996   CONST.S        "GROUP"                        
  29005   ADD.SS                                        
  29007   CPDOWNSP       -16, 4                         
  29015   MOVSP          -4                             
  29021   JMP            29027                          
  29027   MOVSP          -4                             
  29033   CONST.I        1                              
  29039   CONST.O        0x00000000                     
  29045   CPTOPSP        -16, 4                         
  29053   ACTION         GetNearestObjectByTag          
  29058   CPDOWNSP       -20, 4                         
  29066   MOVSP          -4                             
  29072   CPTOPSP        -16, 4                         
  29080   CONST.O        0x00000001                     
  29086   NEQUAL.OO                                     
  29088   JZ             31606                          
  29094   CONST.F        1                              
  29100   CONST.I        0                              
  29106   CPTOPSP        -24, 4                         
  29114   ACTION         ActionMoveToObject             
  29119   CPTOPSP        -20, 4                         
  29127   CPTOPSP        -4, 4                          
  29135   CONST.I        1                              
  29141   EQUAL.II                                      
  29143   JNZ            29243                          
  29149   CPTOPSP        -4, 4                          
  29157   CONST.I        2                              
  29163   EQUAL.II                                      
  29165   JNZ            29822                          
  29171   CPTOPSP        -4, 4                          
  29179   CONST.I        3                              
  29185   EQUAL.II                                      
  29187   JNZ            30238                          
  29193   CPTOPSP        -4, 4                          
  29201   CONST.I        4                              
  29207   EQUAL.II                                      
  29209   JNZ            30583                          
  29215   CPTOPSP        -4, 4                          
  29223   CONST.I        5                              
  29229   EQUAL.II                                      
  29231   JNZ            31127                          
  29237   JMP            31594                          
  29243   CONST.I        1                              
  29249   ACTION         d6                             
  29254   CPDOWNSP       -12, 4                         
  29262   MOVSP          -4                             
  29268   CPTOPSP        -8, 4                          
  29276   CONST.I        1                              
  29282   EQUAL.II                                      
  29284   JZ             29352                          
  29290   CONST.S        "Haha you have "..38           
  29332   CPDOWNSP       -20, 4                         
  29340   MOVSP          -4                             
  29346   JMP            29797                          
  29352   NOP                                           
  29354   CPTOPSP        -8, 4                          
  29362   CONST.I        2                              
  29368   EQUAL.II                                      
  29370   JZ             29432                          
  29376   CONST.S        "I\'ll have anot"..32          
  29412   CPDOWNSP       -20, 4                         
  29420   MOVSP          -4                             
  29426   JMP            29797                          
  29432   NOP                                           
  29434   CPTOPSP        -8, 4                          
  29442   CONST.I        3                              
  29448   EQUAL.II                                      
  29450   JZ             29516                          
  29456   CONST.S        "This is the li"..36           
  29496   CPDOWNSP       -20, 4                         
  29504   MOVSP          -4                             
  29510   JMP            29797                          
  29516   NOP                                           
  29518   CPTOPSP        -8, 4                          
  29526   CONST.I        4                              
  29532   EQUAL.II                                      
  29534   JZ             29598                          
  29540   CONST.S        "It\'s spirits t"..34          
  29578   CPDOWNSP       -20, 4                         
  29586   MOVSP          -4                             
  29592   JMP            29797                          
  29598   NOP                                           
  29600   CPTOPSP        -8, 4                          
  29608   CONST.I        5                              
  29614   EQUAL.II                                      
  29616   JZ             29701                          
  29622   CONST.S        "I saysh itsss "..55           
  29681   CPDOWNSP       -20, 4                         
  29689   MOVSP          -4                             
  29695   JMP            29797                          
  29701   NOP                                           
  29703   CPTOPSP        -8, 4                          
  29711   CONST.I        6                              
  29717   EQUAL.II                                      
  29719   JZ             29797                          
  29725   CONST.S        "I betsss I kin"..48           
  29777   CPDOWNSP       -20, 4                         
  29785   MOVSP          -4                             
  29791   JMP            29797                          
  29797   CONST.I        0                              
  29803   CPTOPSP        -20, 4                         
  29811   ACTION         ActionSpeakString              
  29816   JMP            31594                          
  29822   CONST.I        1                              
  29828   ACTION         d4                             
  29833   CPDOWNSP       -12, 4                         
  29841   MOVSP          -4                             
  29847   CPTOPSP        -8, 4                          
  29855   CONST.I        1                              
  29861   EQUAL.II                                      
  29863   JZ             29976                          
  29869   CONST.S        "Give me a spir"..83           
  29956   CPDOWNSP       -20, 4                         
  29964   MOVSP          -4                             
  29970   JMP            30213                          
  29976   NOP                                           
  29978   CPTOPSP        -8, 4                          
  29986   CONST.I        2                              
  29992   EQUAL.II                                      
  29994   JZ             30082                          
  30000   CONST.S        "A little meat "..58           
  30062   CPDOWNSP       -20, 4                         
  30070   MOVSP          -4                             
  30076   JMP            30213                          
  30082   NOP                                           
  30084   CPTOPSP        -8, 4                          
  30092   CONST.I        3                              
  30098   EQUAL.II                                      
  30100   JZ             30174                          
  30106   CONST.S        "Kin I\'sss have"..44          
  30154   CPDOWNSP       -20, 4                         
  30162   MOVSP          -4                             
  30168   JMP            30213                          
  30174   NOP                                           
  30176   CONST.S        "That is good s"..19           
  30199   CPDOWNSP       -20, 4                         
  30207   MOVSP          -4                             
  30213   CONST.I        0                              
  30219   CPTOPSP        -20, 4                         
  30227   ACTION         ActionSpeakString              
  30232   JMP            31594                          
  30238   CONST.I        1                              
  30244   ACTION         d4                             
  30249   CPDOWNSP       -12, 4                         
  30257   MOVSP          -4                             
  30263   CONST.S        "hic"                          
  30270   CPDOWNSP       -20, 4                         
  30278   MOVSP          -4                             
  30284   CPTOPSP        -8, 4                          
  30292   CONST.I        1                              
  30298   EQUAL.II                                      
  30300   JZ             30335                          
  30306   CONST.F        8                              
  30312   CONST.F        1                              
  30318   CONST.I        15                             
  30324   ACTION         ActionPlayAnimation            
  30329   JMP            30558                          
  30335   NOP                                           
  30337   CPTOPSP        -8, 4                          
  30345   CONST.I        2                              
  30351   EQUAL.II                                      
  30353   JZ             30388                          
  30359   CONST.F        3                              
  30365   CONST.F        1                              
  30371   CONST.I        102                            
  30377   ACTION         ActionPlayAnimation            
  30382   JMP            30558                          
  30388   NOP                                           
  30390   CPTOPSP        -8, 4                          
  30398   CONST.I        3                              
  30404   EQUAL.II                                      
  30406   JZ             30463                          
  30412   CONST.S        "I might need a"..27           
  30443   CPDOWNSP       -20, 4                         
  30451   MOVSP          -4                             
  30457   JMP            30558                          
  30463   NOP                                           
  30465   CPTOPSP        -8, 4                          
  30473   CONST.I        4                              
  30479   EQUAL.II                                      
  30481   JZ             30558                          
  30487   CONST.S        "Tis\' a good ni"..47          
  30538   CPDOWNSP       -20, 4                         
  30546   MOVSP          -4                             
  30552   JMP            30558                          
  30558   CONST.I        0                              
  30564   CPTOPSP        -20, 4                         
  30572   ACTION         ActionSpeakString              
  30577   JMP            31594                          
  30583   CONST.I        1                              
  30589   ACTION         d6                             
  30594   CPDOWNSP       -12, 4                         
  30602   MOVSP          -4                             
  30608   CONST.S        "Your a fine we"..23           
  30635   CPDOWNSP       -20, 4                         
  30643   MOVSP          -4                             
  30649   CPTOPSP        -8, 4                          
  30657   CONST.I        1                              
  30663   EQUAL.II                                      
  30665   JZ             30700                          
  30671   CONST.F        5                              
  30677   CONST.F        1                              
  30683   CONST.I        15                             
  30689   ACTION         ActionPlayAnimation            
  30694   JMP            31102                          
  30700   NOP                                           
  30702   CPTOPSP        -8, 4                          
  30710   CONST.I        2                              
  30716   EQUAL.II                                      
  30718   JZ             30753                          
  30724   CONST.F        4                              
  30730   CONST.F        1                              
  30736   CONST.I        11                             
  30742   ACTION         ActionPlayAnimation            
  30747   JMP            31102                          
  30753   NOP                                           
  30755   CPTOPSP        -8, 4                          
  30763   CONST.I        3                              
  30769   EQUAL.II                                      
  30771   JZ             30824                          
  30777   CONST.S        "Hoy!!!! I need"..23           
  30804   CPDOWNSP       -20, 4                         
  30812   MOVSP          -4                             
  30818   JMP            31102                          
  30824   NOP                                           
  30826   CPTOPSP        -8, 4                          
  30834   CONST.I        4                              
  30840   EQUAL.II                                      
  30842   JZ             30907                          
  30848   CONST.S        "Your not water"..35           
  30887   CPDOWNSP       -20, 4                         
  30895   MOVSP          -4                             
  30901   JMP            31102                          
  30907   NOP                                           
  30909   CPTOPSP        -8, 4                          
  30917   CONST.I        5                              
  30923   EQUAL.II                                      
  30925   JZ             30989                          
  30931   CONST.S        "A drink today,"..34           
  30969   CPDOWNSP       -20, 4                         
  30977   MOVSP          -4                             
  30983   JMP            31102                          
  30989   NOP                                           
  30991   CPTOPSP        -8, 4                          
  30999   CONST.I        6                              
  31005   EQUAL.II                                      
  31007   JZ             31102                          
  31013   CONST.S        "What do you me"..65           
  31082   CPDOWNSP       -20, 4                         
  31090   MOVSP          -4                             
  31096   JMP            31102                          
  31102   CONST.I        0                              
  31108   CPTOPSP        -20, 4                         
  31116   ACTION         ActionSpeakString              
  31121   JMP            31594                          
  31127   CONST.I        1                              
  31133   ACTION         d6                             
  31138   CPDOWNSP       -12, 4                         
  31146   MOVSP          -4                             
  31152   CONST.S        "I tell you it "..23           
  31179   CPDOWNSP       -20, 4                         
  31187   MOVSP          -4                             
  31193   CPTOPSP        -8, 4                          
  31201   CONST.I        1                              
  31207   EQUAL.II                                      
  31209   JZ             31244                          
  31215   CONST.F        5                              
  31221   CONST.F        1                              
  31227   CONST.I        15                             
  31233   ACTION         ActionPlayAnimation            
  31238   JMP            31569                          
  31244   NOP                                           
  31246   CPTOPSP        -8, 4                          
  31254   CONST.I        2                              
  31260   EQUAL.II                                      
  31262   JZ             31297                          
  31268   CONST.F        3                              
  31274   CONST.F        1                              
  31280   CONST.I        109                            
  31286   ACTION         ActionPlayAnimation            
  31291   JMP            31569                          
  31297   NOP                                           
  31299   CPTOPSP        -8, 4                          
  31307   CONST.I        3                              
  31313   EQUAL.II                                      
  31315   JZ             31350                          
  31321   CONST.F        3                              
  31327   CONST.F        1                              
  31333   CONST.I        10                             
  31339   ACTION         ActionPlayAnimation            
  31344   JMP            31569                          
  31350   NOP                                           
  31352   CPTOPSP        -8, 4                          
  31360   CONST.I        4                              
  31366   EQUAL.II                                      
  31368   JZ             31426                          
  31374   CONST.S        "That\'s what th"..28          
  31406   CPDOWNSP       -20, 4                         
  31414   MOVSP          -4                             
  31420   JMP            31569                          
  31426   NOP                                           
  31428   CPTOPSP        -8, 4                          
  31436   CONST.I        5                              
  31442   EQUAL.II                                      
  31444   JZ             31496                          
  31450   CONST.S        "Go on drink so"..22           
  31476   CPDOWNSP       -20, 4                         
  31484   MOVSP          -4                             
  31490   JMP            31569                          
  31496   NOP                                           
  31498   CPTOPSP        -8, 4                          
  31506   CONST.I        6                              
  31512   EQUAL.II                                      
  31514   JZ             31569                          
  31520   CONST.S        "This beats wor"..25           
  31549   CPDOWNSP       -20, 4                         
  31557   MOVSP          -4                             
  31563   JMP            31569                          
  31569   CONST.I        0                              
  31575   CPTOPSP        -20, 4                         
  31583   ACTION         ActionSpeakString              
  31588   JMP            31594                          
  31594   MOVSP          -4                             
  31600   JMP            31606                          
  31606   MOVSP          -20                            
  31612   RET                                           
  31614   RSADD.I                                       
  31616   CONST.I        1                              
  31622   CPDOWNSP       -8, 4                          
  31630   MOVSP          -4                             
  31636   RSADD.O                                       
  31638   RSADD.O                                       
  31640   CONST.F        5                              
  31646   CPTOPSP        -16, 4                         
  31654   CONST.O        0x00000000                     
  31660   CONST.S        "**"                           
  31666   CONST.I        1                              
  31672   JSR            23460                          
  31678   CPDOWNSP       -8, 4                          
  31686   MOVSP          -4                             
  31692   CPTOPSP        -4, 4                          
  31700   CONST.O        0x00000001                     
  31706   NEQUAL.OO                                     
  31708   JZ             31993                          
  31714   CPTOPSP        -4, 4                          
  31722   ACTION         GetMaxHitPoints                
  31727   CPTOPSP        -8, 4                          
  31735   ACTION         GetCurrentHitPoints            
  31740   GT.II                                         
  31742   JZ             31913                          
  31748   CONST.F        0.5                            
  31754   CONST.I        0                              
  31760   CPTOPSP        -12, 4                         
  31768   ACTION         ActionMoveToObject             
  31773   RSADD.E0                                      
  31775   CPTOPSP        -8, 4                          
  31783   ACTION         GetMaxHitPoints                
  31788   CPTOPSP        -12, 4                         
  31796   ACTION         GetCurrentHitPoints            
  31801   SUB.II                                        
  31803   ACTION         EffectHeal                     
  31808   CPDOWNSP       -8, 4                          
  31816   MOVSP          -4                             
  31822   CONST.F        2                              
  31828   CONST.F        1                              
  31834   CONST.I        4                              
  31840   ACTION         ActionPlayAnimation            
  31845   STORESTATE.E0  60, 12                         
  31855   JMP            31896                          
  31861   CONST.F        1.5                            
  31867   CPTOPSP        -12, 4                         
  31875   CPTOPSP        -12, 4                         
  31883   CONST.I        0                              
  31889   ACTION         ApplyEffectToObject            
  31894   RET                                           
  31896   ACTION         ActionDoCommand                
  31901   MOVSP          -4                             
  31907   JMP            31913                          
  31913   CPTOPSP        -8, 4                          
  31921   INCSP.I        -12                            
  31927   MOVSP          -4                             
  31933   RSADD.O                                       
  31935   CONST.F        5                              
  31941   CPTOPSP        -16, 4                         
  31949   CONST.O        0x00000000                     
  31955   CONST.S        "**"                           
  31961   CONST.I        1                              
  31967   JSR            23460                          
  31973   CPDOWNSP       -8, 4                          
  31981   MOVSP          -4                             
  31987   JMP            31692                          
  31993   MOVSP          -8                             
  31999   RET                                           
  32001   RSADD.I                                       
  32003   CONST.I        1                              
  32009   CPDOWNSP       -8, 4                          
  32017   MOVSP          -4                             
  32023   RSADD.I                                       
  32025   CONST.I        0                              
  32031   CPDOWNSP       -8, 4                          
  32039   MOVSP          -4                             
  32045   RSADD.O                                       
  32047   CPTOPSP        -8, 4                          
  32055   NOT.I                                         
  32057   JZ             32334                          
  32063   RSADD.O                                       
  32065   CONST.F        5                              
  32071   CPTOPSP        -20, 4                         
  32079   CONST.O        0x00000000                     
  32085   CONST.S        "**"                           
  32091   CONST.I        1                              
  32097   JSR            23460                          
  32103   CPDOWNSP       -8, 4                          
  32111   MOVSP          -4                             
  32117   CPTOPSP        -12, 4                         
  32125   INCSP.I        -16                            
  32131   MOVSP          -4                             
  32137   CPTOPSP        -4, 4                          
  32145   CONST.O        0x00000001                     
  32151   NEQUAL.OO                                     
  32153   JZ             32306                          
  32159   CPTOPSP        -4, 4                          
  32167   ACTION         GetIsPC                        
  32172   CPTOPSP        -4, 4                          
  32180   JZ             32200                          
  32186   CPTOPSP        -4, 4                          
  32194   JMP            32266                          
  32200   CONST.O        0x00000000                     
  32206   CPTOPSP        -12, 4                         
  32214   ACTION         GetFactionEqual                
  32219   NOT.I                                         
  32221   CPTOPSP        -4, 4                          
  32229   JZ             32266                          
  32235   CONST.S        "nGNBNN"                       
  32245   CONST.O        0x00000000                     
  32251   ACTION         GetLocalInt                    
  32256   CONST.I        0                              
  32262   EQUAL.II                                      
  32264   LOGAND.II                                     
  32266   LOGOR.II                                      
  32268   JZ             32300                          
  32274   CONST.I        1                              
  32280   CPDOWNSP       -12, 4                         
  32288   MOVSP          -4                             
  32294   JMP            32300                          
  32300   JMP            32328                          
  32306   NOP                                           
  32308   CONST.I        1                              
  32314   CPDOWNSP       -12, 4                         
  32322   MOVSP          -4                             
  32328   JMP            32047                          
  32334   CPTOPSP        -4, 4                          
  32342   CONST.O        0x00000001                     
  32348   NEQUAL.OO                                     
  32350   JZ             32470                          
  32356   CONST.F        0.8                            
  32362   CONST.I        0                              
  32368   CPTOPSP        -12, 4                         
  32376   ACTION         ActionMoveToObject             
  32381   CONST.F        2                              
  32387   CONST.F        1                              
  32393   CONST.I        108                            
  32399   ACTION         ActionPlayAnimation            
  32404   CONST.O        0x00000000                     
  32410   CONST.I        18                             
  32416   ACTION         GetHasSkill                    
  32421   JZ             32464                          
  32427   CONST.O        0x00000001                     
  32433   CONST.I        0                              
  32439   CPTOPSP        -12, 4                         
  32447   CONST.I        18                             
  32453   ACTION         ActionUseSkill                 
  32458   JMP            32464                          
  32464   JMP            32470                          
  32470   MOVSP          -12                            
  32476   RET                                           
  32478   RSADD.O                                       
  32480   RSADD.O                                       
  32482   CONST.F        5                              
  32488   CONST.I        1                              
  32494   CONST.O        0x00000000                     
  32500   CONST.S        "NPCACT_CREATE_"..18           
  32522   CONST.I        32                             
  32528   JSR            23460                          
  32534   CPDOWNSP       -8, 4                          
  32542   MOVSP          -4                             
  32548   RSADD.O                                       
  32550   CPTOPSP        -8, 4                          
  32558   CONST.O        0x00000001                     
  32564   NEQUAL.OO                                     
  32566   JZ             32682                          
  32572   CONST.F        1                              
  32578   CONST.I        0                              
  32584   CPTOPSP        -16, 4                         
  32592   ACTION         ActionMoveToObject             
  32597   CONST.F        2                              
  32603   CONST.F        1                              
  32609   CONST.I        13                             
  32615   ACTION         ActionPlayAnimation            
  32620   CONST.S        ""                             
  32624   CONST.I        1                              
  32630   CPTOPSP        -16, 4                         
  32638   ACTION         GetLocation                    
  32643   CPTOPSP        -24, 4                         
  32651   CONST.I        2                              
  32657   ACTION         CreateObject                   
  32662   CPDOWNSP       -8, 4                          
  32670   MOVSP          -4                             
  32676   JMP            32740                          
  32682   NOP                                           
  32684   CONST.S        ""                             
  32688   CONST.I        1                              
  32694   CONST.O        0x00000000                     
  32700   CPTOPSP        -24, 4                         
  32708   ACTION         CreateItemOnObject             
  32713   CPDOWNSP       -8, 4                          
  32721   MOVSP          -4                             
  32727   CPTOPSP        -4, 4                          
  32735   ACTION         ActionPutDownItem              
  32740   MOVSP          -8                             
  32746   MOVSP          -4                             
  32752   RET                                           
  32754   RSADD.O                                       
  32756   RSADD.O                                       
  32758   CONST.F        10                             
  32764   CONST.I        1                              
  32770   CONST.O        0x00000000                     
  32776   CONST.S        "(NW_IT_MSMLMIS"..35           
  32815   CONST.I        2                              
  32821   JSR            23460                          
  32827   CPDOWNSP       -8, 4                          
  32835   MOVSP          -4                             
  32841   CPTOPSP        -4, 4                          
  32849   CONST.O        0x00000001                     
  32855   NEQUAL.OO                                     
  32857   JZ             32949                          
  32863   CONST.F        0.5                            
  32869   CONST.I        0                              
  32875   CPTOPSP        -12, 4                         
  32883   ACTION         ActionMoveToObject             
  32888   CPTOPSP        -4, 4                          
  32896   ACTION         ActionPickUpItem               
  32901   STORESTATE.E0  60, 4                          
  32911   JMP            32938                          
  32917   CONST.F        0                              
  32923   CPTOPSP        -8, 4                          
  32931   ACTION         DestroyObject                  
  32936   RET                                           
  32938   ACTION         ActionDoCommand                
  32943   JMP            32949                          
  32949   MOVSP          -4                             
  32955   RET                                           
  32957   RSADD.F                                       
  32959   RSADD.F                                       
  32961   RSADD.I                                       
  32963   RSADD.I                                       
  32965   RSADD.O                                       
  32967   RSADD.I                                       
  32969   CONST.I        1                              
  32975   ACTION         d6                             
  32980   CPDOWNSP       -8, 4                          
  32988   MOVSP          -4                             
  32994   RSADD.I                                       
  32996   CONST.I        1                              
  33002   CPDOWNSP       -8, 4                          
  33010   MOVSP          -4                             
  33016   CPTOPSP        -4, 4                          
  33024   CPTOPSP        -12, 4                         
  33032   LEQ.II                                        
  33034   JZ             33387                          
  33040   CONST.I        40                             
  33046   ACTION         Random                         
  33051   CONST.I        1                              
  33057   ADD.II                                        
  33059   CPDOWNSP       -20, 4                         
  33067   MOVSP          -4                             
  33073   CPTOPSP        -16, 4                         
  33081   CONST.O        0x00000000                     
  33087   CONST.I        32767                          
  33093   ACTION         GetNearestObject               
  33098   CPDOWNSP       -16, 4                         
  33106   MOVSP          -4                             
  33112   CPTOPSP        -12, 4                         
  33120   CONST.O        0x00000001                     
  33126   EQUAL.OO                                      
  33128   JZ             33212                          
  33134   CONST.I        40                             
  33140   ACTION         Random                         
  33145   CONST.I        1                              
  33151   ADD.II                                        
  33153   CPDOWNSP       -20, 4                         
  33161   MOVSP          -4                             
  33167   CPTOPSP        -16, 4                         
  33175   CONST.O        0x00000000                     
  33181   CONST.I        32767                          
  33187   ACTION         GetNearestObject               
  33192   CPDOWNSP       -16, 4                         
  33200   MOVSP          -4                             
  33206   JMP            33112                          
  33212   CPTOPSP        -12, 4                         
  33220   CONST.O        0x00000000                     
  33226   ACTION         GetDistanceBetween             
  33231   CPDOWNSP       -32, 4                         
  33239   MOVSP          -4                             
  33245   CPTOPSP        -28, 4                         
  33253   ACTION         FloatToInt                     
  33258   CPDOWNSP       -24, 4                         
  33266   MOVSP          -4                             
  33272   CPTOPSP        -20, 4                         
  33280   ACTION         Random                         
  33285   CONST.I        1                              
  33291   ADD.II                                        
  33293   CPDOWNSP       -20, 4                         
  33301   MOVSP          -4                             
  33307   CPTOPSP        -16, 4                         
  33315   ACTION         IntToFloat                     
  33320   CPDOWNSP       -28, 4                         
  33328   MOVSP          -4                             
  33334   CPTOPSP        -24, 4                         
  33342   CONST.I        0                              
  33348   CPTOPSP        -20, 4                         
  33356   ACTION         ActionMoveToObject             
  33361   CPTOPSP        -4, 4                          
  33369   INCSP.I        -8                             
  33375   MOVSP          -4                             
  33381   JMP            33016                          
  33387   MOVSP          -28                            
  33393   RET                                           
  33395   RSADD.S                                       
  33397   CPTOPSP        -8, 4                          
  33405   ACTION         GetStringLength                
  33410   CONST.I        3                              
  33416   SUB.II                                        
  33418   CPTOPSP        -12, 4                         
  33426   ACTION         GetStringRight                 
  33431   CPDOWNSP       -8, 4                          
  33439   MOVSP          -4                             
  33445   RSADD.S                                       
  33447   RSADD.S                                       
  33449   CPTOPSP        -12, 4                         
  33457   JSR            22793                          
  33463   CPDOWNSP       -8, 4                          
  33471   MOVSP          -4                             
  33477   RSADD.S                                       
  33479   CPTOPSP        -8, 4                          
  33487   CPTOPSP        -16, 4                         
  33495   JSR            20668                          
  33501   CPDOWNSP       -12, 4                         
  33509   MOVSP          -4                             
  33515   CONST.I        1                              
  33521   CPTOPSP        -12, 4                         
  33529   ACTION         GetStringLeft                  
  33534   CONST.S        "/"                            
  33539   EQUAL.SS                                      
  33541   JZ             33601                          
  33547   CPTOPSP        -8, 4                          
  33555   ACTION         GetStringLength                
  33560   CONST.I        1                              
  33566   SUB.II                                        
  33568   CPTOPSP        -12, 4                         
  33576   ACTION         GetStringRight                 
  33581   CPDOWNSP       -12, 4                         
  33589   MOVSP          -4                             
  33595   JMP            33601                          
  33601   RSADD.I                                       
  33603   CPTOPSP        -8, 4                          
  33611   ACTION         StringToInt                    
  33616   CPDOWNSP       -8, 4                          
  33624   MOVSP          -4                             
  33630   RSADD.F                                       
  33632   CPTOPSP        -16, 4                         
  33640   ACTION         StringToInt                    
  33645   ACTION         IntToFloat                     
  33650   CONST.F        0.2                            
  33656   MUL.FF                                        
  33658   CPDOWNSP       -8, 4                          
  33666   MOVSP          -4                             
  33672   RSADD.E0                                      
  33674   CONST.I        0                              
  33680   CPTOPSP        -16, 4                         
  33688   ACTION         EffectVisualEffect             
  33693   CPDOWNSP       -8, 4                          
  33701   MOVSP          -4                             
  33707   CPTOPSP        -8, 4                          
  33715   CONST.F        0                              
  33721   EQUAL.FF                                      
  33723   JZ             33766                          
  33729   CONST.F        1                              
  33735   CONST.O        0x00000000                     
  33741   CPTOPSP        -12, 4                         
  33749   CONST.I        0                              
  33755   ACTION         ApplyEffectToObject            
  33760   JMP            33801                          
  33766   NOP                                           
  33768   CPTOPSP        -8, 4                          
  33776   CONST.O        0x00000000                     
  33782   CPTOPSP        -12, 4                         
  33790   CONST.I        1                              
  33796   ACTION         ApplyEffectToObject            
  33801   MOVSP          -20                            
  33807   MOVSP          -4                             
  33813   RET                                           
  33815   RSADD.S                                       
  33817   CPTOPSP        -8, 4                          
  33825   ACTION         GetStringLength                
  33830   CONST.I        4                              
  33836   SUB.II                                        
  33838   CPTOPSP        -12, 4                         
  33846   ACTION         GetStringRight                 
  33851   CPDOWNSP       -8, 4                          
  33859   MOVSP          -4                             
  33865   RSADD.S                                       
  33867   RSADD.S                                       
  33869   CPTOPSP        -12, 4                         
  33877   JSR            22793                          
  33883   CPDOWNSP       -8, 4                          
  33891   MOVSP          -4                             
  33897   RSADD.S                                       
  33899   CPTOPSP        -8, 4                          
  33907   CPTOPSP        -16, 4                         
  33915   JSR            20668                          
  33921   CPDOWNSP       -12, 4                         
  33929   MOVSP          -4                             
  33935   CONST.I        1                              
  33941   CPTOPSP        -12, 4                         
  33949   ACTION         GetStringLeft                  
  33954   CONST.S        "/"                            
  33959   EQUAL.SS                                      
  33961   JZ             34021                          
  33967   CPTOPSP        -8, 4                          
  33975   ACTION         GetStringLength                
  33980   CONST.I        1                              
  33986   SUB.II                                        
  33988   CPTOPSP        -12, 4                         
  33996   ACTION         GetStringRight                 
  34001   CPDOWNSP       -12, 4                         
  34009   MOVSP          -4                             
  34015   JMP            34021                          
  34021   RSADD.I                                       
  34023   CPTOPSP        -8, 4                          
  34031   ACTION         StringToInt                    
  34036   CPDOWNSP       -8, 4                          
  34044   MOVSP          -4                             
  34050   RSADD.F                                       
  34052   CPTOPSP        -16, 4                         
  34060   ACTION         StringToInt                    
  34065   ACTION         IntToFloat                     
  34070   CONST.F        0.2                            
  34076   MUL.FF                                        
  34078   CPDOWNSP       -8, 4                          
  34086   MOVSP          -4                             
  34092   CPTOPSP        -4, 4                          
  34100   CONST.F        4                              
  34106   GT.FF                                         
  34108   JZ             34126                          
  34114   JSR            35875                          
  34120   JMP            34126                          
  34126   RSADD.I                                       
  34128   CONST.I        0                              
  34134   CPDOWNSP       -8, 4                          
  34142   MOVSP          -4                             
  34148   CPTOPSP        -12, 4                         
  34156   CPTOPSP        -4, 4                          
  34164   CONST.I        1                              
  34170   EQUAL.II                                      
  34172   JNZ            34844                          
  34178   CPTOPSP        -4, 4                          
  34186   CONST.I        2                              
  34192   EQUAL.II                                      
  34194   JNZ            34870                          
  34200   CPTOPSP        -4, 4                          
  34208   CONST.I        3                              
  34214   EQUAL.II                                      
  34216   JNZ            34896                          
  34222   CPTOPSP        -4, 4                          
  34230   CONST.I        4                              
  34236   EQUAL.II                                      
  34238   JNZ            34922                          
  34244   CPTOPSP        -4, 4                          
  34252   CONST.I        5                              
  34258   EQUAL.II                                      
  34260   JNZ            34948                          
  34266   CPTOPSP        -4, 4                          
  34274   CONST.I        6                              
  34280   EQUAL.II                                      
  34282   JNZ            34974                          
  34288   CPTOPSP        -4, 4                          
  34296   CONST.I        7                              
  34302   EQUAL.II                                      
  34304   JNZ            35000                          
  34310   CPTOPSP        -4, 4                          
  34318   CONST.I        8                              
  34324   EQUAL.II                                      
  34326   JNZ            35026                          
  34332   CPTOPSP        -4, 4                          
  34340   CONST.I        9                              
  34346   EQUAL.II                                      
  34348   JNZ            35052                          
  34354   CPTOPSP        -4, 4                          
  34362   CONST.I        10                             
  34368   EQUAL.II                                      
  34370   JNZ            35078                          
  34376   CPTOPSP        -4, 4                          
  34384   CONST.I        11                             
  34390   EQUAL.II                                      
  34392   JNZ            35104                          
  34398   CPTOPSP        -4, 4                          
  34406   CONST.I        12                             
  34412   EQUAL.II                                      
  34414   JNZ            35130                          
  34420   CPTOPSP        -4, 4                          
  34428   CONST.I        13                             
  34434   EQUAL.II                                      
  34436   JNZ            35156                          
  34442   CPTOPSP        -4, 4                          
  34450   CONST.I        14                             
  34456   EQUAL.II                                      
  34458   JNZ            35182                          
  34464   CPTOPSP        -4, 4                          
  34472   CONST.I        15                             
  34478   EQUAL.II                                      
  34480   JNZ            35208                          
  34486   CPTOPSP        -4, 4                          
  34494   CONST.I        16                             
  34500   EQUAL.II                                      
  34502   JNZ            35234                          
  34508   CPTOPSP        -4, 4                          
  34516   CONST.I        17                             
  34522   EQUAL.II                                      
  34524   JNZ            35260                          
  34530   CPTOPSP        -4, 4                          
  34538   CONST.I        18                             
  34544   EQUAL.II                                      
  34546   JNZ            35286                          
  34552   CPTOPSP        -4, 4                          
  34560   CONST.I        19                             
  34566   EQUAL.II                                      
  34568   JNZ            35312                          
  34574   CPTOPSP        -4, 4                          
  34582   CONST.I        20                             
  34588   EQUAL.II                                      
  34590   JNZ            35338                          
  34596   CPTOPSP        -4, 4                          
  34604   CONST.I        21                             
  34610   EQUAL.II                                      
  34612   JNZ            35364                          
  34618   CPTOPSP        -4, 4                          
  34626   CONST.I        22                             
  34632   EQUAL.II                                      
  34634   JNZ            35390                          
  34640   CPTOPSP        -4, 4                          
  34648   CONST.I        23                             
  34654   EQUAL.II                                      
  34656   JNZ            35416                          
  34662   CPTOPSP        -4, 4                          
  34670   CONST.I        24                             
  34676   EQUAL.II                                      
  34678   JNZ            35442                          
  34684   CPTOPSP        -4, 4                          
  34692   CONST.I        25                             
  34698   EQUAL.II                                      
  34700   JNZ            35468                          
  34706   CPTOPSP        -4, 4                          
  34714   CONST.I        26                             
  34720   EQUAL.II                                      
  34722   JNZ            35494                          
  34728   CPTOPSP        -4, 4                          
  34736   CONST.I        27                             
  34742   EQUAL.II                                      
  34744   JNZ            35520                          
  34750   CPTOPSP        -4, 4                          
  34758   CONST.I        28                             
  34764   EQUAL.II                                      
  34766   JNZ            35546                          
  34772   CPTOPSP        -4, 4                          
  34780   CONST.I        29                             
  34786   EQUAL.II                                      
  34788   JNZ            35572                          
  34794   CPTOPSP        -4, 4                          
  34802   CONST.I        30                             
  34808   EQUAL.II                                      
  34810   JNZ            35598                          
  34816   CPTOPSP        -4, 4                          
  34824   CONST.I        31                             
  34830   EQUAL.II                                      
  34832   JNZ            35624                          
  34838   JMP            35650                          
  34844   CONST.I        105                            
  34850   CPDOWNSP       -12, 4                         
  34858   MOVSP          -4                             
  34864   JMP            35676                          
  34870   CONST.I        113                            
  34876   CPDOWNSP       -12, 4                         
  34884   MOVSP          -4                             
  34890   JMP            35676                          
  34896   CONST.I        107                            
  34902   CPDOWNSP       -12, 4                         
  34910   MOVSP          -4                             
  34916   JMP            35676                          
  34922   CONST.I        100                            
  34928   CPDOWNSP       -12, 4                         
  34936   MOVSP          -4                             
  34942   JMP            35676                          
  34948   CONST.I        101                            
  34954   CPDOWNSP       -12, 4                         
  34962   MOVSP          -4                             
  34968   JMP            35676                          
  34974   CONST.I        103                            
  34980   CPDOWNSP       -12, 4                         
  34988   MOVSP          -4                             
  34994   JMP            35676                          
  35000   CONST.I        102                            
  35006   CPDOWNSP       -12, 4                         
  35014   MOVSP          -4                             
  35020   JMP            35676                          
  35026   CONST.I        112                            
  35032   CPDOWNSP       -12, 4                         
  35040   MOVSP          -4                             
  35046   JMP            35676                          
  35052   CONST.I        104                            
  35058   CPDOWNSP       -12, 4                         
  35066   MOVSP          -4                             
  35072   JMP            35676                          
  35078   CONST.I        106                            
  35084   CPDOWNSP       -12, 4                         
  35092   MOVSP          -4                             
  35098   JMP            35676                          
  35104   CONST.I        108                            
  35110   CPDOWNSP       -12, 4                         
  35118   MOVSP          -4                             
  35124   JMP            35676                          
  35130   CONST.I        109                            
  35136   CPDOWNSP       -12, 4                         
  35144   MOVSP          -4                             
  35150   JMP            35676                          
  35156   CONST.I        110                            
  35162   CPDOWNSP       -12, 4                         
  35170   MOVSP          -4                             
  35176   JMP            35676                          
  35182   CONST.I        111                            
  35188   CPDOWNSP       -12, 4                         
  35196   MOVSP          -4                             
  35202   JMP            35676                          
  35208   CONST.I        16                             
  35214   CPDOWNSP       -12, 4                         
  35222   MOVSP          -4                             
  35228   JMP            35676                          
  35234   CONST.I        12                             
  35240   CPDOWNSP       -12, 4                         
  35248   MOVSP          -4                             
  35254   JMP            35676                          
  35260   CONST.I        13                             
  35266   CPDOWNSP       -12, 4                         
  35274   MOVSP          -4                             
  35280   JMP            35676                          
  35286   CONST.I        2                              
  35292   CPDOWNSP       -12, 4                         
  35300   MOVSP          -4                             
  35306   JMP            35676                          
  35312   CONST.I        5                              
  35318   CPDOWNSP       -12, 4                         
  35326   MOVSP          -4                             
  35332   JMP            35676                          
  35338   CONST.I        3                              
  35344   CPDOWNSP       -12, 4                         
  35352   MOVSP          -4                             
  35358   JMP            35676                          
  35364   CONST.I        0                              
  35370   CPDOWNSP       -12, 4                         
  35378   MOVSP          -4                             
  35384   JMP            35676                          
  35390   CONST.I        15                             
  35396   CPDOWNSP       -12, 4                         
  35404   MOVSP          -4                             
  35410   JMP            35676                          
  35416   CONST.I        14                             
  35422   CPDOWNSP       -12, 4                         
  35430   MOVSP          -4                             
  35436   JMP            35676                          
  35442   CONST.I        1                              
  35448   CPDOWNSP       -12, 4                         
  35456   MOVSP          -4                             
  35462   JMP            35676                          
  35468   CONST.I        6                              
  35474   CPDOWNSP       -12, 4                         
  35482   MOVSP          -4                             
  35488   JMP            35676                          
  35494   CONST.I        7                              
  35500   CPDOWNSP       -12, 4                         
  35508   MOVSP          -4                             
  35514   JMP            35676                          
  35520   CONST.I        10                             
  35526   CPDOWNSP       -12, 4                         
  35534   MOVSP          -4                             
  35540   JMP            35676                          
  35546   CONST.I        11                             
  35552   CPDOWNSP       -12, 4                         
  35560   MOVSP          -4                             
  35566   JMP            35676                          
  35572   CONST.I        8                              
  35578   CPDOWNSP       -12, 4                         
  35586   MOVSP          -4                             
  35592   JMP            35676                          
  35598   CONST.I        9                              
  35604   CPDOWNSP       -12, 4                         
  35612   MOVSP          -4                             
  35618   JMP            35676                          
  35624   CONST.I        4                              
  35630   CPDOWNSP       -12, 4                         
  35638   MOVSP          -4                             
  35644   JMP            35676                          
  35650   CONST.I        102                            
  35656   CPDOWNSP       -12, 4                         
  35664   MOVSP          -4                             
  35670   JMP            35676                          
  35676   MOVSP          -4                             
  35682   CPTOPSP        -8, 4                          
  35690   CONST.F        1                              
  35696   CPTOPSP        -12, 4                         
  35704   ACTION         ActionPlayAnimation            
  35709   CPTOPSP        -8, 4                          
  35717   CONST.F        6                              
  35723   DIV.FF                                        
  35725   ACTION         FloatToInt                     
  35730   CPDOWNSP       -16, 4                         
  35738   MOVSP          -4                             
  35744   CPTOPSP        -12, 4                         
  35752   INCSP.I        -16                            
  35758   MOVSP          -4                             
  35764   CPTOPSP        -8, 4                          
  35772   CONST.F        4                              
  35778   GT.FF                                         
  35780   JZ             35829                          
  35786   STORESTATE.E0  60, 24                         
  35796   JMP            35810                          
  35802   JSR            35969                          
  35808   RET                                           
  35810   CPTOPSP        -8, 4                          
  35818   ACTION         DelayCommand                   
  35823   JMP            35829                          
  35829   CPTOPSP        -12, 4                         
  35837   CONST.S        "nGNBMaxHB"                    
  35850   CONST.O        0x00000000                     
  35856   ACTION         SetLocalInt                    
  35861   MOVSP          -20                            
  35867   MOVSP          -4                             
  35873   RET                                           
  35875   CONST.I        0                              
  35881   JZ             35934                          
  35887   CONST.O        0x00000000                     
  35893   ACTION         GetTag                         
  35898   CONST.S        " nGNBDisabled="..18           
  35920   ADD.SS                                        
  35922   JSR            21544                          
  35928   JMP            35934                          
  35934   CONST.I        1                              
  35940   CONST.S        "nGNBDisabled"                 
  35956   CONST.O        0x00000000                     
  35962   ACTION         SetLocalInt                    
  35967   RET                                           
  35969   CONST.I        0                              
  35975   JZ             36029                          
  35981   CONST.O        0x00000000                     
  35987   ACTION         GetTag                         
  35992   CONST.S        " nGNBDisabled="..19           
  36015   ADD.SS                                        
  36017   JSR            21544                          
  36023   JMP            36029                          
  36029   CONST.I        0                              
  36035   CONST.S        "nGNBDisabled"                 
  36051   CONST.O        0x00000000                     
  36057   ACTION         SetLocalInt                    
  36062   RET                                           
  36064   RSADD.S                                       
  36066   CPTOPSP        -8, 4                          
  36074   ACTION         GetStringLength                
  36079   CONST.I        2                              
  36085   SUB.II                                        
  36087   CPTOPSP        -12, 4                         
  36095   ACTION         GetStringRight                 
  36100   CPDOWNSP       -8, 4                          
  36108   MOVSP          -4                             
  36114   RSADD.S                                       
  36116   RSADD.S                                       
  36118   CPTOPSP        -12, 4                         
  36126   JSR            22793                          
  36132   CPDOWNSP       -8, 4                          
  36140   MOVSP          -4                             
  36146   RSADD.S                                       
  36148   CPTOPSP        -8, 4                          
  36156   CPTOPSP        -16, 4                         
  36164   JSR            20668                          
  36170   CPDOWNSP       -12, 4                         
  36178   MOVSP          -4                             
  36184   CONST.I        1                              
  36190   CPTOPSP        -12, 4                         
  36198   ACTION         GetStringLeft                  
  36203   CONST.S        "/"                            
  36208   EQUAL.SS                                      
  36210   JZ             36270                          
  36216   CPTOPSP        -8, 4                          
  36224   ACTION         GetStringLength                
  36229   CONST.I        1                              
  36235   SUB.II                                        
  36237   CPTOPSP        -12, 4                         
  36245   ACTION         GetStringRight                 
  36250   CPDOWNSP       -12, 4                         
  36258   MOVSP          -4                             
  36264   JMP            36270                          
  36270   RSADD.O                                       
  36272   CONST.I        1                              
  36278   CONST.O        0x00000000                     
  36284   CPTOPSP        -16, 4                         
  36292   ACTION         GetNearestObjectByTag          
  36297   CPDOWNSP       -8, 4                          
  36305   MOVSP          -4                             
  36311   CPTOPSP        -4, 4                          
  36319   CONST.O        0x00000001                     
  36325   NEQUAL.OO                                     
  36327   CPTOPSP        -4, 4                          
  36335   JZ             36370                          
  36341   CPTOPSP        -8, 4                          
  36349   CONST.O        0x00000000                     
  36355   ACTION         GetDistanceBetween             
  36360   CONST.F        10.1                           
  36366   LT.FF                                         
  36368   LOGAND.II                                     
  36370   JZ             36642                          
  36376   CONST.F        1                              
  36382   CONST.I        0                              
  36388   CPTOPSP        -12, 4                         
  36396   ACTION         ActionMoveToObject             
  36401   CPTOPSP        -12, 4                         
  36409   CONST.S        "F"                            
  36414   EQUAL.SS                                      
  36416   JZ             36451                          
  36422   CONST.F        5                              
  36428   CONST.F        1                              
  36434   CONST.I        10                             
  36440   ACTION         ActionPlayAnimation            
  36445   JMP            36607                          
  36451   NOP                                           
  36453   CPTOPSP        -12, 4                         
  36461   CONST.S        "P"                            
  36466   EQUAL.SS                                      
  36468   JZ             36503                          
  36474   CONST.F        5                              
  36480   CONST.F        1                              
  36486   CONST.I        9                              
  36492   ACTION         ActionPlayAnimation            
  36497   JMP            36607                          
  36503   NOP                                           
  36505   CPTOPSP        -12, 4                         
  36513   CONST.S        "N"                            
  36518   EQUAL.SS                                      
  36520   JZ             36555                          
  36526   CONST.F        5                              
  36532   CONST.F        1                              
  36538   CONST.I        8                              
  36544   ACTION         ActionPlayAnimation            
  36549   JMP            36607                          
  36555   NOP                                           
  36557   CPTOPSP        -12, 4                         
  36565   CONST.S        "L"                            
  36570   EQUAL.SS                                      
  36572   JZ             36607                          
  36578   CONST.F        5                              
  36584   CONST.F        1                              
  36590   CONST.I        11                             
  36596   ACTION         ActionPlayAnimation            
  36601   JMP            36607                          
  36607   CONST.I        1                              
  36613   CONST.I        0                              
  36619   CONST.S        ""                             
  36623   CPTOPSP        -16, 4                         
  36631   ACTION         ActionStartConversation        
  36636   JMP            36642                          
  36642   MOVSP          -12                            
  36648   MOVSP          -4                             
  36654   RET                                           
  36656   RSADD.S                                       
  36658   CPTOPSP        -8, 4                          
  36666   CPDOWNSP       -8, 4                          
  36674   MOVSP          -4                             
  36680   CONST.I        4                              
  36686   CPTOPSP        -8, 4                          
  36694   ACTION         GetStringLeft                  
  36699   CONST.S        "FOTG"                         
  36707   EQUAL.SS                                      
  36709   JZ             36769                          
  36715   CPTOPSP        -4, 4                          
  36723   ACTION         GetStringLength                
  36728   CONST.I        4                              
  36734   SUB.II                                        
  36736   CPTOPSP        -8, 4                          
  36744   ACTION         GetStringRight                 
  36749   CPDOWNSP       -8, 4                          
  36757   MOVSP          -4                             
  36763   JMP            36819                          
  36769   NOP                                           
  36771   CPTOPSP        -4, 4                          
  36779   ACTION         GetStringLength                
  36784   CONST.I        2                              
  36790   SUB.II                                        
  36792   CPTOPSP        -8, 4                          
  36800   ACTION         GetStringRight                 
  36805   CPDOWNSP       -8, 4                          
  36813   MOVSP          -4                             
  36819   RSADD.S                                       
  36821   RSADD.S                                       
  36823   CPTOPSP        -12, 4                         
  36831   JSR            22793                          
  36837   CPDOWNSP       -8, 4                          
  36845   MOVSP          -4                             
  36851   RSADD.S                                       
  36853   CPTOPSP        -8, 4                          
  36861   CPTOPSP        -16, 4                         
  36869   JSR            20668                          
  36875   CPDOWNSP       -12, 4                         
  36883   MOVSP          -4                             
  36889   CONST.I        1                              
  36895   CPTOPSP        -12, 4                         
  36903   ACTION         GetStringLeft                  
  36908   CONST.S        "/"                            
  36913   EQUAL.SS                                      
  36915   JZ             36975                          
  36921   CPTOPSP        -8, 4                          
  36929   ACTION         GetStringLength                
  36934   CONST.I        1                              
  36940   SUB.II                                        
  36942   CPTOPSP        -12, 4                         
  36950   ACTION         GetStringRight                 
  36955   CPDOWNSP       -12, 4                         
  36963   MOVSP          -4                             
  36969   JMP            36975                          
  36975   RSADD.O                                       
  36977   CONST.I        1                              
  36983   CONST.O        0x00000000                     
  36989   CPTOPSP        -16, 4                         
  36997   ACTION         GetNearestObjectByTag          
  37002   CPDOWNSP       -8, 4                          
  37010   MOVSP          -4                             
  37016   CPTOPSP        -4, 4                          
  37024   CONST.O        0x00000001                     
  37030   NEQUAL.OO                                     
  37032   CPTOPSP        -4, 4                          
  37040   JZ             37075                          
  37046   CPTOPSP        -8, 4                          
  37054   CONST.O        0x00000000                     
  37060   ACTION         GetDistanceBetween             
  37065   CONST.F        10.1                           
  37071   LT.FF                                         
  37073   LOGAND.II                                     
  37075   JZ             37143                          
  37081   CPTOPSP        -12, 4                         
  37089   ACTION         StringToInt                    
  37094   CONST.S        "nGNBMaxHB"                    
  37107   CONST.O        0x00000000                     
  37113   ACTION         SetLocalInt                    
  37118   CONST.F        3                              
  37124   CPTOPSP        -8, 4                          
  37132   ACTION         ActionForceFollowObject        
  37137   JMP            37143                          
  37143   MOVSP          -12                            
  37149   MOVSP          -4                             
  37155   RET                                           
  37157   RSADD.I                                       
  37159   CONST.I        0                              
  37165   CPDOWNSP       -8, 4                          
  37173   MOVSP          -4                             
  37179   RSADD.I                                       
  37181   CONST.I        1                              
  37187   CPDOWNSP       -8, 4                          
  37195   MOVSP          -4                             
  37201   RSADD.O                                       
  37203   RSADD.E0                                      
  37205   CPTOPSP        -16, 4                         
  37213   NOT.I                                         
  37215   JZ             37409                          
  37221   RSADD.O                                       
  37223   CONST.F        8                              
  37229   CPTOPSP        -20, 4                         
  37237   CONST.O        0x00000000                     
  37243   CONST.S        "**"                           
  37249   CONST.I        1                              
  37255   JSR            23460                          
  37261   CPDOWNSP       -12, 4                         
  37269   MOVSP          -4                             
  37275   CPTOPSP        -12, 4                         
  37283   INCSP.I        -16                            
  37289   MOVSP          -4                             
  37295   CPTOPSP        -8, 4                          
  37303   CONST.O        0x00000001                     
  37309   NEQUAL.OO                                     
  37311   JZ             37381                          
  37317   CONST.O        0x00000000                     
  37323   ACTION         GetHitDice                     
  37328   CPTOPSP        -12, 4                         
  37336   ACTION         GetHitDice                     
  37341   GEQ.II                                        
  37343   JZ             37375                          
  37349   CONST.I        1                              
  37355   CPDOWNSP       -20, 4                         
  37363   MOVSP          -4                             
  37369   JMP            37375                          
  37375   JMP            37403                          
  37381   NOP                                           
  37383   CONST.I        1                              
  37389   CPDOWNSP       -20, 4                         
  37397   MOVSP          -4                             
  37403   JMP            37205                          
  37409   CPTOPSP        -8, 4                          
  37417   CONST.O        0x00000001                     
  37423   NEQUAL.OO                                     
  37425   JZ             37631                          
  37431   CONST.F        0.8                            
  37437   CONST.I        1                              
  37443   CPTOPSP        -16, 4                         
  37451   ACTION         ActionMoveToObject             
  37456   CONST.F        3                              
  37462   CONST.F        1                              
  37468   CONST.I        10                             
  37474   ACTION         ActionPlayAnimation            
  37479   ACTION         EffectKnockdown                
  37484   CPDOWNSP       -8, 4                          
  37492   MOVSP          -4                             
  37498   STORESTATE.E0  60, 16                         
  37508   JMP            37527                          
  37514   CONST.I        0                              
  37520   ACTION         ClearAllActions                
  37525   RET                                           
  37527   CPTOPSP        -8, 4                          
  37535   ACTION         AssignCommand                  
  37540   STORESTATE.E0  60, 16                         
  37550   JMP            37614                          
  37556   STORESTATE.E0  60, 16                         
  37566   JMP            37607                          
  37572   CONST.F        3                              
  37578   CPTOPSP        -12, 4                         
  37586   CPTOPSP        -12, 4                         
  37594   CONST.I        1                              
  37600   ACTION         ApplyEffectToObject            
  37605   RET                                           
  37607   ACTION         ActionDoCommand                
  37612   RET                                           
  37614   CONST.F        1                              
  37620   ACTION         DelayCommand                   
  37625   JMP            37631                          
  37631   MOVSP          -16                            
  37637   RET                                           
  37639   RSADD.S                                       
  37641   CPTOPSP        -8, 4                          
  37649   ACTION         GetStringLength                
  37654   CONST.I        2                              
  37660   SUB.II                                        
  37662   CPTOPSP        -12, 4                         
  37670   ACTION         GetStringRight                 
  37675   CPDOWNSP       -8, 4                          
  37683   MOVSP          -4                             
  37689   RSADD.S                                       
  37691   RSADD.S                                       
  37693   CPTOPSP        -12, 4                         
  37701   JSR            22793                          
  37707   CPDOWNSP       -8, 4                          
  37715   MOVSP          -4                             
  37721   RSADD.S                                       
  37723   RSADD.S                                       
  37725   CPTOPSP        -12, 4                         
  37733   CPTOPSP        -20, 4                         
  37741   JSR            20668                          
  37747   CPDOWNSP       -8, 4                          
  37755   MOVSP          -4                             
  37761   RSADD.O                                       
  37763   RSADD.O                                       
  37765   CONST.I        1                              
  37771   CPTOPSP        -16, 4                         
  37779   ACTION         GetStringLeft                  
  37784   CONST.S        "/"                            
  37789   EQUAL.SS                                      
  37791   JZ             37851                          
  37797   CPTOPSP        -12, 4                         
  37805   ACTION         GetStringLength                
  37810   CONST.I        1                              
  37816   SUB.II                                        
  37818   CPTOPSP        -16, 4                         
  37826   ACTION         GetStringRight                 
  37831   CPDOWNSP       -16, 4                         
  37839   MOVSP          -4                             
  37845   JMP            37851                          
  37851   CONST.I        1                              
  37857   CONST.O        0x00000000                     
  37863   CPTOPSP        -20, 4                         
  37871   ACTION         GetNearestObjectByTag          
  37876   CPDOWNSP       -8, 4                          
  37884   MOVSP          -4                             
  37890   CONST.O        0x00000000                     
  37896   CPTOPSP        -8, 4                          
  37904   ACTION         GetDistanceBetween             
  37909   CONST.F        10                             
  37915   GT.FF                                         
  37917   JZ             37949                          
  37923   CONST.O        0x00000001                     
  37929   CPDOWNSP       -8, 4                          
  37937   MOVSP          -4                             
  37943   JMP            37949                          
  37949   CPTOPSP        -4, 4                          
  37957   CONST.O        0x00000001                     
  37963   NEQUAL.OO                                     
  37965   JZ             38159                          
  37971   CONST.F        1                              
  37977   CONST.I        0                              
  37983   CPTOPSP        -12, 4                         
  37991   ACTION         ActionMoveToObject             
  37996   CONST.F        5                              
  38002   CONST.F        1                              
  38008   CONST.I        13                             
  38014   ACTION         ActionPlayAnimation            
  38019   CONST.S        ""                             
  38023   CONST.I        1                              
  38029   CPTOPSP        -12, 4                         
  38037   ACTION         GetLocation                    
  38042   CPTOPSP        -28, 4                         
  38050   CONST.I        64                             
  38056   ACTION         CreateObject                   
  38061   CPDOWNSP       -12, 4                         
  38069   MOVSP          -4                             
  38075   STORESTATE.E0  60, 24                         
  38085   JMP            38142                          
  38091   STORESTATE.E0  60, 24                         
  38101   JMP            38127                          
  38107   CPTOPSP        -4, 4                          
  38115   ACTION         GetFacing                      
  38120   ACTION         SetFacing                      
  38125   RET                                           
  38127   CPTOPSP        -8, 4                          
  38135   ACTION         AssignCommand                  
  38140   RET                                           
  38142   CONST.F        5                              
  38148   ACTION         DelayCommand                   
  38153   JMP            38314                          
  38159   NOP                                           
  38161   CONST.F        5                              
  38167   CONST.F        1                              
  38173   CONST.I        13                             
  38179   ACTION         ActionPlayAnimation            
  38184   CONST.S        ""                             
  38188   CONST.I        1                              
  38194   CONST.O        0x00000000                     
  38200   ACTION         GetLocation                    
  38205   CPTOPSP        -28, 4                         
  38213   CONST.I        64                             
  38219   ACTION         CreateObject                   
  38224   CPDOWNSP       -12, 4                         
  38232   MOVSP          -4                             
  38238   STORESTATE.E0  60, 24                         
  38248   JMP            38303                          
  38254   STORESTATE.E0  60, 24                         
  38264   JMP            38288                          
  38270   CONST.O        0x00000000                     
  38276   ACTION         GetFacing                      
  38281   ACTION         SetFacing                      
  38286   RET                                           
  38288   CPTOPSP        -8, 4                          
  38296   ACTION         AssignCommand                  
  38301   RET                                           
  38303   CONST.F        5                              
  38309   ACTION         DelayCommand                   
  38314   MOVSP          -20                            
  38320   MOVSP          -4                             
  38326   RET                                           
  38328   RSADD.S                                       
  38330   CPTOPSP        -8, 4                          
  38338   ACTION         GetStringLength                
  38343   CONST.I        2                              
  38349   SUB.II                                        
  38351   CPTOPSP        -12, 4                         
  38359   ACTION         GetStringRight                 
  38364   CPDOWNSP       -8, 4                          
  38372   MOVSP          -4                             
  38378   RSADD.O                                       
  38380   CONST.I        1                              
  38386   CONST.O        0x00000000                     
  38392   CPTOPSP        -16, 4                         
  38400   ACTION         GetNearestObjectByTag          
  38405   CPDOWNSP       -8, 4                          
  38413   MOVSP          -4                             
  38419   CPTOPSP        -4, 4                          
  38427   CONST.O        0x00000001                     
  38433   NEQUAL.OO                                     
  38435   JZ             38560                          
  38441   CONST.O        0x00000000                     
  38447   CPTOPSP        -8, 4                          
  38455   ACTION         GetDistanceBetween             
  38460   CONST.F        8.1                            
  38466   LT.FF                                         
  38468   JZ             38554                          
  38474   CONST.F        1                              
  38480   CONST.I        1                              
  38486   CPTOPSP        -12, 4                         
  38494   ACTION         ActionMoveToObject             
  38499   CONST.I        1                              
  38505   CPTOPSP        -8, 4                          
  38513   ACTION         ActionAttack                   
  38518   CONST.F        2                              
  38524   ACTION         ActionWait                     
  38529   CONST.I        1                              
  38535   CPTOPSP        -8, 4                          
  38543   ACTION         ActionAttack                   
  38548   JMP            38554                          
  38554   JMP            38560                          
  38560   MOVSP          -8                             
  38566   MOVSP          -4                             
  38572   RET                                           
  38574   RSADD.S                                       
  38576   CONST.S        "Why don\'t you "..42          
  38622   CPDOWNSP       -8, 4                          
  38630   MOVSP          -4                             
  38636   RSADD.O                                       
  38638   RSADD.I                                       
  38640   CONST.I        1                              
  38646   CPDOWNSP       -8, 4                          
  38654   MOVSP          -4                             
  38660   RSADD.I                                       
  38662   CONST.I        0                              
  38668   CPDOWNSP       -8, 4                          
  38676   MOVSP          -4                             
  38682   CONST.I        3                              
  38688   ACTION         Random                         
  38693   CPTOPSP        -4, 4                          
  38701   CONST.I        0                              
  38707   EQUAL.II                                      
  38709   JNZ            38743                          
  38715   CPTOPSP        -4, 4                          
  38723   CONST.I        1                              
  38729   EQUAL.II                                      
  38731   JNZ            38799                          
  38737   JMP            38853                          
  38743   CONST.S        "Are you lookin"..32           
  38779   CPDOWNSP       -24, 4                         
  38787   MOVSP          -4                             
  38793   JMP            38859                          
  38799   CONST.S        "Would you like"..36           
  38839   CPDOWNSP       -24, 4                         
  38847   MOVSP          -4                             
  38853   JMP            38859                          
  38859   MOVSP          -4                             
  38865   CPTOPSP        -4, 4                          
  38873   NOT.I                                         
  38875   CPTOPSP        -4, 4                          
  38883   JZ             38907                          
  38889   CPTOPSP        -12, 4                         
  38897   CONST.I        10                             
  38903   LT.II                                         
  38905   LOGAND.II                                     
  38907   JZ             39101                          
  38913   RSADD.O                                       
  38915   CONST.F        15                             
  38921   CPTOPSP        -16, 4                         
  38929   CONST.O        0x00000000                     
  38935   CONST.S        "**"                           
  38941   CONST.I        1                              
  38947   JSR            23460                          
  38953   CPDOWNSP       -16, 4                         
  38961   MOVSP          -4                             
  38967   CPTOPSP        -8, 4                          
  38975   INCSP.I        -12                            
  38981   MOVSP          -4                             
  38987   CPTOPSP        -12, 4                         
  38995   CONST.O        0x00000001                     
  39001   NEQUAL.OO                                     
  39003   JZ             39073                          
  39009   CPTOPSP        -12, 4                         
  39017   ACTION         GetGender                      
  39022   CONST.O        0x00000000                     
  39028   ACTION         GetGender                      
  39033   NEQUAL.II                                     
  39035   JZ             39067                          
  39041   CONST.I        1                              
  39047   CPDOWNSP       -8, 4                          
  39055   MOVSP          -4                             
  39061   JMP            39067                          
  39067   JMP            39095                          
  39073   NOP                                           
  39075   CONST.I        1                              
  39081   CPDOWNSP       -8, 4                          
  39089   MOVSP          -4                             
  39095   JMP            38865                          
  39101   CPTOPSP        -12, 4                         
  39109   CONST.O        0x00000001                     
  39115   NEQUAL.OO                                     
  39117   JZ             39214                          
  39123   CONST.F        0.8                            
  39129   CONST.I        0                              
  39135   CPTOPSP        -20, 4                         
  39143   ACTION         ActionMoveToObject             
  39148   CPTOPSP        -12, 4                         
  39156   ACTION         GetPosition                    
  39161   ACTION         SetFacingPoint                 
  39166   CONST.I        0                              
  39172   CPTOPSP        -20, 4                         
  39180   ACTION         ActionSpeakString              
  39185   CONST.F        3                              
  39191   CONST.F        1                              
  39197   CONST.I        8                              
  39203   ACTION         ActionPlayAnimation            
  39208   JMP            39214                          
  39214   MOVSP          -16                            
  39220   RET                                           
  39222   RSADD.I                                       
  39224   CONST.I        0                              
  39230   CPDOWNSP       -8, 4                          
  39238   MOVSP          -4                             
  39244   RSADD.I                                       
  39246   CONST.I        1                              
  39252   CPDOWNSP       -8, 4                          
  39260   MOVSP          -4                             
  39266   RSADD.O                                       
  39268   CPTOPSP        -12, 4                         
  39276   NOT.I                                         
  39278   JZ             39947                          
  39284   RSADD.O                                       
  39286   CONST.F        10                             
  39292   CPTOPSP        -16, 4                         
  39300   CONST.O        0x00000000                     
  39306   CONST.S        "**"                           
  39312   CONST.I        1                              
  39318   JSR            23460                          
  39324   CPDOWNSP       -8, 4                          
  39332   MOVSP          -4                             
  39338   CPTOPSP        -8, 4                          
  39346   INCSP.I        -12                            
  39352   MOVSP          -4                             
  39358   CPTOPSP        -4, 4                          
  39366   CONST.O        0x00000001                     
  39372   NEQUAL.OO                                     
  39374   JZ             39919                          
  39380   CPTOPSP        -16, 4                         
  39388   CONST.I        0                              
  39394   EQUAL.II                                      
  39396   CPTOPSP        -4, 4                          
  39404   JZ             39433                          
  39410   CPTOPSP        -8, 4                          
  39418   ACTION         GetGender                      
  39423   CONST.I        1                              
  39429   EQUAL.II                                      
  39431   LOGAND.II                                     
  39433   JZ             39465                          
  39439   CONST.I        1                              
  39445   CPDOWNSP       -16, 4                         
  39453   MOVSP          -4                             
  39459   JMP            39913                          
  39465   NOP                                           
  39467   CPTOPSP        -16, 4                         
  39475   CONST.I        1                              
  39481   EQUAL.II                                      
  39483   CPTOPSP        -4, 4                          
  39491   JZ             39520                          
  39497   CPTOPSP        -8, 4                          
  39505   ACTION         GetGender                      
  39510   CONST.I        0                              
  39516   EQUAL.II                                      
  39518   LOGAND.II                                     
  39520   JZ             39552                          
  39526   CONST.I        1                              
  39532   CPDOWNSP       -16, 4                         
  39540   MOVSP          -4                             
  39546   JMP            39913                          
  39552   NOP                                           
  39554   CPTOPSP        -16, 4                         
  39562   CONST.I        2                              
  39568   EQUAL.II                                      
  39570   JZ             39602                          
  39576   CONST.I        1                              
  39582   CPDOWNSP       -16, 4                         
  39590   MOVSP          -4                             
  39596   JMP            39913                          
  39602   NOP                                           
  39604   CPTOPSP        -16, 4                         
  39612   CONST.I        3                              
  39618   EQUAL.II                                      
  39620   CPTOPSP        -4, 4                          
  39628   JZ             39649                          
  39634   CPTOPSP        -8, 4                          
  39642   ACTION         GetIsPC                        
  39647   LOGAND.II                                     
  39649   JZ             39681                          
  39655   CONST.I        1                              
  39661   CPDOWNSP       -16, 4                         
  39669   MOVSP          -4                             
  39675   JMP            39913                          
  39681   NOP                                           
  39683   CPTOPSP        -16, 4                         
  39691   CONST.I        4                              
  39697   EQUAL.II                                      
  39699   CPTOPSP        -4, 4                          
  39707   JZ             39728                          
  39713   CPTOPSP        -8, 4                          
  39721   ACTION         GetIsPC                        
  39726   LOGAND.II                                     
  39728   CPTOPSP        -4, 4                          
  39736   JZ             39765                          
  39742   CPTOPSP        -8, 4                          
  39750   ACTION         GetGender                      
  39755   CONST.I        1                              
  39761   EQUAL.II                                      
  39763   LOGAND.II                                     
  39765   JZ             39797                          
  39771   CONST.I        1                              
  39777   CPDOWNSP       -16, 4                         
  39785   MOVSP          -4                             
  39791   JMP            39913                          
  39797   NOP                                           
  39799   CPTOPSP        -16, 4                         
  39807   CONST.I        5                              
  39813   EQUAL.II                                      
  39815   CPTOPSP        -4, 4                          
  39823   JZ             39844                          
  39829   CPTOPSP        -8, 4                          
  39837   ACTION         GetIsPC                        
  39842   LOGAND.II                                     
  39844   CPTOPSP        -4, 4                          
  39852   JZ             39881                          
  39858   CPTOPSP        -8, 4                          
  39866   ACTION         GetGender                      
  39871   CONST.I        0                              
  39877   EQUAL.II                                      
  39879   LOGAND.II                                     
  39881   JZ             39913                          
  39887   CONST.I        1                              
  39893   CPDOWNSP       -16, 4                         
  39901   MOVSP          -4                             
  39907   JMP            39913                          
  39913   JMP            39941                          
  39919   NOP                                           
  39921   CONST.I        1                              
  39927   CPDOWNSP       -16, 4                         
  39935   MOVSP          -4                             
  39941   JMP            39268                          
  39947   CPTOPSP        -4, 4                          
  39955   CONST.O        0x00000001                     
  39961   NEQUAL.OO                                     
  39963   JZ             40019                          
  39969   CONST.F        1.5                            
  39975   CONST.I        0                              
  39981   CPTOPSP        -12, 4                         
  39989   ACTION         ActionMoveToObject             
  39994   CONST.F        1.5                            
  40000   CPTOPSP        -8, 4                          
  40008   ACTION         ActionForceFollowObject        
  40013   JMP            40019                          
  40019   MOVSP          -12                            
  40025   MOVSP          -4                             
  40031   RET                                           
  40033   RSADD.I                                       
  40035   CONST.I        0                              
  40041   CPDOWNSP       -8, 4                          
  40049   MOVSP          -4                             
  40055   RSADD.I                                       
  40057   CONST.I        1                              
  40063   CPDOWNSP       -8, 4                          
  40071   MOVSP          -4                             
  40077   RSADD.O                                       
  40079   CPTOPSP        -12, 4                         
  40087   NOT.I                                         
  40089   JZ             40381                          
  40095   RSADD.O                                       
  40097   CONST.F        8                              
  40103   CPTOPSP        -16, 4                         
  40111   CONST.O        0x00000000                     
  40117   CONST.S        "**"                           
  40123   CONST.I        1                              
  40129   JSR            23460                          
  40135   CPDOWNSP       -8, 4                          
  40143   MOVSP          -4                             
  40149   CPTOPSP        -8, 4                          
  40157   INCSP.I        -12                            
  40163   MOVSP          -4                             
  40169   CPTOPSP        -4, 4                          
  40177   CONST.O        0x00000001                     
  40183   NEQUAL.OO                                     
  40185   JZ             40353                          
  40191   CPTOPSP        -16, 4                         
  40199   CONST.I        0                              
  40205   EQUAL.II                                      
  40207   CPTOPSP        -4, 4                          
  40215   JZ             40236                          
  40221   CPTOPSP        -8, 4                          
  40229   ACTION         GetIsPC                        
  40234   LOGAND.II                                     
  40236   JZ             40268                          
  40242   CONST.I        1                              
  40248   CPDOWNSP       -16, 4                         
  40256   MOVSP          -4                             
  40262   JMP            40268                          
  40268   CPTOPSP        -16, 4                         
  40276   CONST.I        1                              
  40282   EQUAL.II                                      
  40284   CPTOPSP        -4, 4                          
  40292   JZ             40315                          
  40298   CPTOPSP        -8, 4                          
  40306   ACTION         GetIsPC                        
  40311   NOT.I                                         
  40313   LOGAND.II                                     
  40315   JZ             40347                          
  40321   CONST.I        1                              
  40327   CPDOWNSP       -16, 4                         
  40335   MOVSP          -4                             
  40341   JMP            40347                          
  40347   JMP            40375                          
  40353   NOP                                           
  40355   CONST.I        1                              
  40361   CPDOWNSP       -16, 4                         
  40369   MOVSP          -4                             
  40375   JMP            40079                          
  40381   CPTOPSP        -4, 4                          
  40389   CONST.O        0x00000001                     
  40395   NEQUAL.OO                                     
  40397   JZ             40568                          
  40403   JSR            35875                          
  40409   CONST.F        1.8                            
  40415   CONST.I        1                              
  40421   CPTOPSP        -12, 4                         
  40429   ACTION         ActionMoveToObject             
  40434   STORESTATE.E0  60, 16                         
  40444   JMP            40470                          
  40450   CPTOPSP        -4, 4                          
  40458   ACTION         GetPosition                    
  40463   ACTION         SetFacingPoint                 
  40468   RET                                           
  40470   ACTION         ActionDoCommand                
  40475   CONST.F        7                              
  40481   CONST.F        1                              
  40487   CONST.I        4                              
  40493   ACTION         ActionPlayAnimation            
  40498   STORESTATE.E0  60, 16                         
  40508   JMP            40522                          
  40514   JSR            35969                          
  40520   RET                                           
  40522   ACTION         ActionDoCommand                
  40527   STORESTATE.E0  60, 16                         
  40537   JMP            40551                          
  40543   JSR            35969                          
  40549   RET                                           
  40551   CONST.F        20                             
  40557   ACTION         DelayCommand                   
  40562   JMP            40568                          
  40568   MOVSP          -12                            
  40574   MOVSP          -4                             
  40580   RET                                           
  40582   RSADD.O                                       
  40584   RSADD.O                                       
  40586   CONST.F        5                              
  40592   CONST.I        1                              
  40598   CONST.O        0x00000000                     
  40604   CONST.S        "**"                           
  40610   CONST.I        64                             
  40616   JSR            23460                          
  40622   CPDOWNSP       -8, 4                          
  40630   MOVSP          -4                             
  40636   RSADD.F                                       
  40638   CPTOPSP        -8, 4                          
  40646   CONST.O        0x00000001                     
  40652   NEQUAL.OO                                     
  40654   JZ             40771                          
  40660   CONST.O        0x00000000                     
  40666   CPTOPSP        -12, 4                         
  40674   ACTION         GetDistanceBetween             
  40679   CPDOWNSP       -8, 4                          
  40687   MOVSP          -4                             
  40693   CPTOPSP        -4, 4                          
  40701   CONST.F        1.2                            
  40707   GT.FF                                         
  40709   JZ             40746                          
  40715   CONST.F        1.2                            
  40721   CONST.I        0                              
  40727   CPTOPSP        -16, 4                         
  40735   ACTION         ActionMoveToObject             
  40740   JMP            40746                          
  40746   CONST.I        1                              
  40752   CPTOPSP        -12, 4                         
  40760   ACTION         ActionAttack                   
  40765   JMP            40771                          
  40771   MOVSP          -8                             
  40777   RET                                           
  40779   RSADD.I                                       
  40781   CONST.I        1                              
  40787   CPDOWNSP       -8, 4                          
  40795   MOVSP          -4                             
  40801   RSADD.I                                       
  40803   CONST.I        0                              
  40809   CPDOWNSP       -8, 4                          
  40817   MOVSP          -4                             
  40823   RSADD.I                                       
  40825   CONST.I        0                              
  40831   CPDOWNSP       -8, 4                          
  40839   MOVSP          -4                             
  40845   RSADD.O                                       
  40847   CONST.O        0x00000000                     
  40853   ACTION         GetArea                        
  40858   CPDOWNSP       -8, 4                          
  40866   MOVSP          -4                             
  40872   RSADD.O                                       
  40874   RSADD.O                                       
  40876   CONST.F        5                              
  40882   CPTOPSP        -28, 4                         
  40890   CONST.O        0x00000000                     
  40896   CONST.S        "(LampPost|Braz"..85           
  40985   CONST.I        64                             
  40991   JSR            23460                          
  40997   CPDOWNSP       -8, 4                          
  41005   MOVSP          -4                             
  41011   CPTOPSP        -4, 4                          
  41019   CONST.O        0x00000001                     
  41025   NEQUAL.OO                                     
  41027   JZ             41352                          
  41033   CPTOPSP        -24, 4                         
  41041   CONST.I        0                              
  41047   EQUAL.II                                      
  41049   JZ             41101                          
  41055   CONST.I        1                              
  41061   CPDOWNSP       -20, 4                         
  41069   MOVSP          -4                             
  41075   CONST.I        1                              
  41081   CPDOWNSP       -16, 4                         
  41089   MOVSP          -4                             
  41095   JMP            41101                          
  41101   CONST.F        0.5                            
  41107   CONST.I        0                              
  41113   CPTOPSP        -12, 4                         
  41121   ACTION         ActionMoveToObject             
  41126   CPTOPSP        -16, 4                         
  41134   CONST.S        "nOffOn"                       
  41144   CONST.O        0x00000000                     
  41150   ACTION         SetLocalInt                    
  41155   CPTOPSP        -4, 4                          
  41163   ACTION         ActionInteractObject           
  41168   CPTOPSP        -12, 4                         
  41176   CPTOPSP        -8, 4                          
  41184   ACTION         SetPlaceableIllumination       
  41189   CPTOPSP        -20, 4                         
  41197   INCSP.I        -24                            
  41203   MOVSP          -4                             
  41209   RSADD.O                                       
  41211   CONST.F        5                              
  41217   CPTOPSP        -28, 4                         
  41225   CONST.O        0x00000000                     
  41231   CONST.S        "(LampPost|Braz"..85           
  41320   CONST.I        64                             
  41326   JSR            23460                          
  41332   CPDOWNSP       -8, 4                          
  41340   MOVSP          -4                             
  41346   JMP            41011                          
  41352   CPTOPSP        -8, 4                          
  41360   ACTION         RecomputeStaticLighting        
  41365   MOVSP          -20                            
  41371   MOVSP          -4                             
  41377   RET                                           
  41379   RSADD.E0                                      
  41381   CPTOPSP        -8, 4                          
  41389   CPTOPSP        -4, 4                          
  41397   CONST.I        0                              
  41403   EQUAL.II                                      
  41405   JNZ            41439                          
  41411   CPTOPSP        -4, 4                          
  41419   CONST.I        1                              
  41425   EQUAL.II                                      
  41427   JNZ            41476                          
  41433   JMP            41513                          
  41439   CONST.I        0                              
  41445   CONST.I        74                             
  41451   ACTION         EffectVisualEffect             
  41456   CPDOWNSP       -12, 4                         
  41464   MOVSP          -4                             
  41470   JMP            41550                          
  41476   CONST.I        0                              
  41482   CONST.I        195                            
  41488   ACTION         EffectVisualEffect             
  41493   CPDOWNSP       -12, 4                         
  41501   MOVSP          -4                             
  41507   JMP            41550                          
  41513   CONST.I        0                              
  41519   CONST.I        71                             
  41525   ACTION         EffectVisualEffect             
  41530   CPDOWNSP       -12, 4                         
  41538   MOVSP          -4                             
  41544   JMP            41550                          
  41550   MOVSP          -4                             
  41556   CONST.F        5                              
  41562   CONST.O        0x00000000                     
  41568   CPTOPSP        -12, 4                         
  41576   CONST.I        1                              
  41582   ACTION         ApplyEffectToObject            
  41587   MOVSP          -4                             
  41593   MOVSP          -4                             
  41599   RET                                           
  41601   RSADD.I                                       
  41603   CONST.I        0                              
  41609   CPDOWNSP       -8, 4                          
  41617   MOVSP          -4                             
  41623   RSADD.I                                       
  41625   CONST.I        1                              
  41631   CPDOWNSP       -8, 4                          
  41639   MOVSP          -4                             
  41645   RSADD.O                                       
  41647   CPTOPSP        -12, 4                         
  41655   NOT.I                                         
  41657   JZ             41889                          
  41663   RSADD.O                                       
  41665   CONST.F        12                             
  41671   CPTOPSP        -16, 4                         
  41679   CONST.O        0x00000000                     
  41685   CONST.S        "**"                           
  41691   CONST.I        1                              
  41697   JSR            23460                          
  41703   CPDOWNSP       -8, 4                          
  41711   MOVSP          -4                             
  41717   CPTOPSP        -8, 4                          
  41725   INCSP.I        -12                            
  41731   MOVSP          -4                             
  41737   CPTOPSP        -4, 4                          
  41745   CONST.O        0x00000001                     
  41751   NEQUAL.OO                                     
  41753   JZ             41861                          
  41759   CPTOPSP        -4, 4                          
  41767   ACTION         GetIsPC                        
  41772   CPTOPSP        -4, 4                          
  41780   JZ             41800                          
  41786   CPTOPSP        -4, 4                          
  41794   JMP            41821                          
  41800   CONST.O        0x00000000                     
  41806   CPTOPSP        -12, 4                         
  41814   ACTION         GetFactionEqual                
  41819   NOT.I                                         
  41821   LOGOR.II                                      
  41823   JZ             41855                          
  41829   CONST.I        1                              
  41835   CPDOWNSP       -16, 4                         
  41843   MOVSP          -4                             
  41849   JMP            41855                          
  41855   JMP            41883                          
  41861   NOP                                           
  41863   CONST.I        1                              
  41869   CPDOWNSP       -16, 4                         
  41877   MOVSP          -4                             
  41883   JMP            41647                          
  41889   CPTOPSP        -4, 4                          
  41897   CONST.O        0x00000001                     
  41903   NEQUAL.OO                                     
  41905   JZ             42023                          
  41911   CONST.F        1                              
  41917   CONST.I        1                              
  41923   CPTOPSP        -12, 4                         
  41931   ACTION         ActionMoveToObject             
  41936   CONST.I        0                              
  41942   CPTOPSP        -8, 4                          
  41950   ACTION         ActionAttack                   
  41955   CONST.F        180                            
  41961   CONST.I        0                              
  41967   CONST.O        0x00000000                     
  41973   CPTOPSP        -16, 4                         
  41981   ACTION         SetIsTemporaryEnemy            
  41986   CONST.F        180                            
  41992   CONST.I        0                              
  41998   CPTOPSP        -12, 4                         
  42006   CONST.O        0x00000000                     
  42012   ACTION         SetIsTemporaryEnemy            
  42017   JMP            42023                          
  42023   MOVSP          -12                            
  42029   RET                                           
  42031   RSADD.S                                       
  42033   CPTOPSP        -8, 4                          
  42041   CPDOWNSP       -8, 4                          
  42049   MOVSP          -4                             
  42055   CONST.I        5                              
  42061   CPTOPSP        -8, 4                          
  42069   ACTION         GetStringLeft                  
  42074   CONST.S        "LYRIC"                        
  42083   EQUAL.SS                                      
  42085   JZ             42145                          
  42091   CPTOPSP        -4, 4                          
  42099   ACTION         GetStringLength                
  42104   CONST.I        5                              
  42110   SUB.II                                        
  42112   CPTOPSP        -8, 4                          
  42120   ACTION         GetStringRight                 
  42125   CPDOWNSP       -8, 4                          
  42133   MOVSP          -4                             
  42139   JMP            42234                          
  42145   NOP                                           
  42147   CONST.I        2                              
  42153   CPTOPSP        -8, 4                          
  42161   ACTION         GetStringLeft                  
  42166   CONST.S        "LY"                           
  42172   EQUAL.SS                                      
  42174   JZ             42234                          
  42180   CPTOPSP        -4, 4                          
  42188   ACTION         GetStringLength                
  42193   CONST.I        2                              
  42199   SUB.II                                        
  42201   CPTOPSP        -8, 4                          
  42209   ACTION         GetStringRight                 
  42214   CPDOWNSP       -8, 4                          
  42222   MOVSP          -4                             
  42228   JMP            42234                          
  42234   RSADD.O                                       
  42236   CPTOPSP        -8, 4                          
  42244   ACTION         GetWaypointByTag               
  42249   CPDOWNSP       -8, 4                          
  42257   MOVSP          -4                             
  42263   RSADD.I                                       
  42265   CONST.I        1                              
  42271   CPDOWNSP       -8, 4                          
  42279   MOVSP          -4                             
  42285   CPTOPSP        -8, 4                          
  42293   CONST.O        0x00000001                     
  42299   NEQUAL.OO                                     
  42301   JZ             42560                          
  42307   JSR            35875                          
  42313   CONST.I        0                              
  42319   CPTOPSP        -12, 4                         
  42327   ACTION         GetName                        
  42332   CPDOWNSP       -16, 4                         
  42340   MOVSP          -4                             
  42346   CPTOPSP        -12, 4                         
  42354   ACTION         GetStringLength                
  42359   CONST.I        0                              
  42365   GT.II                                         
  42367   JZ             42429                          
  42373   RSADD.S                                       
  42375   CPTOPSP        -16, 4                         
  42383   JSR            42658                          
  42389   CPDOWNSP       -16, 4                         
  42397   MOVSP          -4                             
  42403   CPTOPSP        -4, 4                          
  42411   INCSP.I        -8                             
  42417   MOVSP          -4                             
  42423   JMP            42346                          
  42429   CPTOPSP        -4, 4                          
  42437   INCSP.I        -8                             
  42443   MOVSP          -4                             
  42449   CONST.F        2                              
  42455   CONST.F        1                              
  42461   CONST.I        105                            
  42467   ACTION         ActionPlayAnimation            
  42472   STORESTATE.E0  60, 16                         
  42482   JMP            42496                          
  42488   JSR            35969                          
  42494   RET                                           
  42496   CPTOPSP        -4, 4                          
  42504   ACTION         IntToFloat                     
  42509   CONST.F        4.6                            
  42515   MUL.FF                                        
  42517   ACTION         DelayCommand                   
  42522   CPTOPSP        -4, 4                          
  42530   CONST.S        "nGNBMaxHB"                    
  42543   CONST.O        0x00000000                     
  42549   ACTION         SetLocalInt                    
  42554   JMP            42644                          
  42560   NOP                                           
  42562   CONST.I        0                              
  42568   CONST.S        "Normally I wou"..67           
  42639   ACTION         ActionSpeakString              
  42644   MOVSP          -12                            
  42650   MOVSP          -4                             
  42656   RET                                           
  42658   RSADD.S                                       
  42660   CPTOPSP        -8, 4                          
  42668   CPDOWNSP       -8, 4                          
  42676   MOVSP          -4                             
  42682   RSADD.S                                       
  42684   RSADD.S                                       
  42686   CPTOPSP        -12, 4                         
  42694   JSR            22793                          
  42700   CPDOWNSP       -8, 4                          
  42708   MOVSP          -4                             
  42714   RSADD.S                                       
  42716   CPTOPSP        -8, 4                          
  42724   CPTOPSP        -16, 4                         
  42732   JSR            20668                          
  42738   CPDOWNSP       -12, 4                         
  42746   MOVSP          -4                             
  42752   CONST.I        1                              
  42758   CPTOPSP        -12, 4                         
  42766   ACTION         GetStringLeft                  
  42771   CONST.S        "/"                            
  42776   EQUAL.SS                                      
  42778   JZ             42838                          
  42784   CPTOPSP        -8, 4                          
  42792   ACTION         GetStringLength                
  42797   CONST.I        1                              
  42803   SUB.II                                        
  42805   CPTOPSP        -12, 4                         
  42813   ACTION         GetStringRight                 
  42818   CPDOWNSP       -12, 4                         
  42826   MOVSP          -4                             
  42832   JMP            42838                          
  42838   CPTOPSP        -4, 4                          
  42846   CONST.F        4                              
  42852   JSR            42906                          
  42858   CPTOPSP        -8, 4                          
  42866   CPDOWNSP       -20, 4                         
  42874   MOVSP          -12                            
  42880   JMP            42898                          
  42886   MOVSP          -4                             
  42892   MOVSP          -8                             
  42898   MOVSP          -4                             
  42904   RET                                           
  42906   RSADD.I                                       
  42908   CONST.I        1                              
  42914   ACTION         d4                             
  42919   CPDOWNSP       -8, 4                          
  42927   MOVSP          -4                             
  42933   CPTOPSP        -8, 4                          
  42941   ACTION         ActionWait                     
  42946   CPTOPSP        -4, 4                          
  42954   CONST.I        1                              
  42960   EQUAL.II                                      
  42962   JZ             42997                          
  42968   CONST.F        2                              
  42974   CONST.F        1                              
  42980   CONST.I        109                            
  42986   ACTION         ActionPlayAnimation            
  42991   JMP            43156                          
  42997   NOP                                           
  42999   CPTOPSP        -4, 4                          
  43007   CONST.I        2                              
  43013   EQUAL.II                                      
  43015   JZ             43050                          
  43021   CONST.F        2                              
  43027   CONST.F        1                              
  43033   CONST.I        110                            
  43039   ACTION         ActionPlayAnimation            
  43044   JMP            43156                          
  43050   NOP                                           
  43052   CPTOPSP        -4, 4                          
  43060   CONST.I        3                              
  43066   EQUAL.II                                      
  43068   JZ             43103                          
  43074   CONST.F        2                              
  43080   CONST.F        1                              
  43086   CONST.I        111                            
  43092   ACTION         ActionPlayAnimation            
  43097   JMP            43156                          
  43103   NOP                                           
  43105   CPTOPSP        -4, 4                          
  43113   CONST.I        4                              
  43119   EQUAL.II                                      
  43121   JZ             43156                          
  43127   CONST.F        2                              
  43133   CONST.F        1                              
  43139   CONST.I        107                            
  43145   ACTION         ActionPlayAnimation            
  43150   JMP            43156                          
  43156   CONST.I        0                              
  43162   CPTOPSP        -16, 4                         
  43170   ACTION         ActionSpeakString              
  43175   MOVSP          -4                             
  43181   MOVSP          -8                             
  43187   RET                                           
  43189   RSADD.I                                       
  43191   CONST.I        1                              
  43197   CPDOWNSP       -8, 4                          
  43205   MOVSP          -4                             
  43211   RSADD.O                                       
  43213   RSADD.O                                       
  43215   CONST.F        10                             
  43221   CPTOPSP        -16, 4                         
  43229   CONST.O        0x00000000                     
  43235   CONST.S        "**"                           
  43241   CONST.I        1                              
  43247   JSR            23460                          
  43253   CPDOWNSP       -8, 4                          
  43261   MOVSP          -4                             
  43267   CONST.O        0x00000000                     
  43273   CONST.I        294                            
  43279   ACTION         GetHasFeat                     
  43284   JZ             43532                          
  43290   CPTOPSP        -4, 4                          
  43298   CONST.O        0x00000001                     
  43304   NEQUAL.OO                                     
  43306   JZ             43526                          
  43312   RSADD.I                                       
  43314   CPTOPSP        -8, 4                          
  43322   JSR            43540                          
  43328   JZ             43446                          
  43334   CONST.F        2                              
  43340   CONST.I        1                              
  43346   CPTOPSP        -12, 4                         
  43354   ACTION         ActionMoveToObject             
  43359   CPTOPSP        -4, 4                          
  43367   CONST.I        294                            
  43373   ACTION         ActionUseFeat                  
  43378   CONST.F        180                            
  43384   CONST.I        0                              
  43390   CONST.O        0x00000000                     
  43396   CPTOPSP        -16, 4                         
  43404   ACTION         SetIsTemporaryEnemy            
  43409   CONST.F        180                            
  43415   CONST.I        0                              
  43421   CPTOPSP        -12, 4                         
  43429   CONST.O        0x00000000                     
  43435   ACTION         SetIsTemporaryEnemy            
  43440   JMP            43446                          
  43446   CPTOPSP        -8, 4                          
  43454   INCSP.I        -12                            
  43460   MOVSP          -4                             
  43466   RSADD.O                                       
  43468   CONST.F        10                             
  43474   CPTOPSP        -16, 4                         
  43482   CONST.O        0x00000000                     
  43488   CONST.S        "**"                           
  43494   CONST.I        1                              
  43500   JSR            23460                          
  43506   CPDOWNSP       -8, 4                          
  43514   MOVSP          -4                             
  43520   JMP            43290                          
  43526   JMP            43532                          
  43532   MOVSP          -8                             
  43538   RET                                           
  43540   RSADD.I                                       
  43542   CONST.I        0                              
  43548   CPDOWNSP       -8, 4                          
  43556   MOVSP          -4                             
  43562   CPTOPSP        -8, 4                          
  43570   CONST.I        1                              
  43576   ACTION         GetClassByPosition             
  43581   CONST.I        19                             
  43587   EQUAL.II                                      
  43589   JZ             43621                          
  43595   CONST.I        1                              
  43601   CPDOWNSP       -8, 4                          
  43609   MOVSP          -4                             
  43615   JMP            43743                          
  43621   NOP                                           
  43623   CPTOPSP        -8, 4                          
  43631   CONST.I        2                              
  43637   ACTION         GetClassByPosition             
  43642   CONST.I        19                             
  43648   EQUAL.II                                      
  43650   JZ             43682                          
  43656   CONST.I        1                              
  43662   CPDOWNSP       -8, 4                          
  43670   MOVSP          -4                             
  43676   JMP            43743                          
  43682   NOP                                           
  43684   CPTOPSP        -8, 4                          
  43692   CONST.I        3                              
  43698   ACTION         GetClassByPosition             
  43703   CONST.I        19                             
  43709   EQUAL.II                                      
  43711   JZ             43743                          
  43717   CONST.I        1                              
  43723   CPDOWNSP       -8, 4                          
  43731   MOVSP          -4                             
  43737   JMP            43743                          
  43743   CPTOPSP        -4, 4                          
  43751   CPDOWNSP       -16, 4                         
  43759   MOVSP          -8                             
  43765   JMP            43783                          
  43771   MOVSP          -4                             
  43777   MOVSP          -4                             
  43783   MOVSP          -4                             
  43789   RET                                           
  43791   RSADD.S                                       
  43793   CONST.S        "I really don\'t"..32          
  43829   CPDOWNSP       -8, 4                          
  43837   MOVSP          -4                             
  43843   RSADD.I                                       
  43845   CONST.I        9                              
  43851   ACTION         Random                         
  43856   CPDOWNSP       -8, 4                          
  43864   MOVSP          -4                             
  43870   CPTOPSP        -12, 4                         
  43878   CPTOPSP        -4, 4                          
  43886   CONST.I        0                              
  43892   EQUAL.II                                      
  43894   JNZ            44104                          
  43900   CPTOPSP        -4, 4                          
  43908   CONST.I        1                              
  43914   EQUAL.II                                      
  43916   JNZ            45031                          
  43922   CPTOPSP        -4, 4                          
  43930   CONST.I        2                              
  43936   EQUAL.II                                      
  43938   JNZ            45932                          
  43944   CPTOPSP        -4, 4                          
  43952   CONST.I        3                              
  43958   EQUAL.II                                      
  43960   JNZ            47016                          
  43966   CPTOPSP        -4, 4                          
  43974   CONST.I        4                              
  43980   EQUAL.II                                      
  43982   JNZ            47634                          
  43988   CPTOPSP        -4, 4                          
  43996   CONST.I        5                              
  44002   EQUAL.II                                      
  44004   JNZ            48322                          
  44010   CPTOPSP        -4, 4                          
  44018   CONST.I        6                              
  44024   EQUAL.II                                      
  44026   JNZ            49032                          
  44032   CPTOPSP        -4, 4                          
  44040   CONST.I        7                              
  44046   EQUAL.II                                      
  44048   JNZ            49886                          
  44054   CPTOPSP        -4, 4                          
  44062   CONST.I        8                              
  44068   EQUAL.II                                      
  44070   JNZ            50686                          
  44076   CPTOPSP        -4, 4                          
  44084   CONST.I        9                              
  44090   EQUAL.II                                      
  44092   JNZ            51355                          
  44098   JMP            52173                          
  44104   CPTOPSP        -8, 4                          
  44112   CONST.I        0                              
  44118   EQUAL.II                                      
  44120   JZ             44208                          
  44126   CONST.S        "Don\'t it beat "..58          
  44188   CPDOWNSP       -16, 4                         
  44196   MOVSP          -4                             
  44202   JMP            45025                          
  44208   NOP                                           
  44210   CPTOPSP        -8, 4                          
  44218   CONST.I        1                              
  44224   EQUAL.II                                      
  44226   JZ             44298                          
  44232   CONST.S        "I just done my"..42           
  44278   CPDOWNSP       -16, 4                         
  44286   MOVSP          -4                             
  44292   JMP            45025                          
  44298   NOP                                           
  44300   CPTOPSP        -8, 4                          
  44308   CONST.I        2                              
  44314   EQUAL.II                                      
  44316   JZ             44422                          
  44322   CONST.S        "I seen an ogre"..76           
  44402   CPDOWNSP       -16, 4                         
  44410   MOVSP          -4                             
  44416   JMP            45025                          
  44422   NOP                                           
  44424   CPTOPSP        -8, 4                          
  44432   CONST.I        3                              
  44438   EQUAL.II                                      
  44440   JZ             44512                          
  44446   CONST.S        "Some of the wa"..42           
  44492   CPDOWNSP       -16, 4                         
  44500   MOVSP          -4                             
  44506   JMP            45025                          
  44512   NOP                                           
  44514   CPTOPSP        -8, 4                          
  44522   CONST.I        4                              
  44528   EQUAL.II                                      
  44530   JZ             44598                          
  44536   CONST.S        "A nice ale usu"..38           
  44578   CPDOWNSP       -16, 4                         
  44586   MOVSP          -4                             
  44592   JMP            45025                          
  44598   NOP                                           
  44600   CPTOPSP        -8, 4                          
  44608   CONST.I        5                              
  44614   EQUAL.II                                      
  44616   JZ             44728                          
  44622   CONST.S        "Once I had to "..82           
  44708   CPDOWNSP       -16, 4                         
  44716   MOVSP          -4                             
  44722   JMP            45025                          
  44728   NOP                                           
  44730   CPTOPSP        -8, 4                          
  44738   CONST.I        6                              
  44744   EQUAL.II                                      
  44746   JZ             44815                          
  44752   CONST.S        "I need to find"..39           
  44795   CPDOWNSP       -16, 4                         
  44803   MOVSP          -4                             
  44809   JMP            45025                          
  44815   NOP                                           
  44817   CPTOPSP        -8, 4                          
  44825   CONST.I        7                              
  44831   EQUAL.II                                      
  44833   JZ             44923                          
  44839   CONST.S        "I think spirit"..60           
  44903   CPDOWNSP       -16, 4                         
  44911   MOVSP          -4                             
  44917   JMP            45025                          
  44923   NOP                                           
  44925   CPTOPSP        -8, 4                          
  44933   CONST.I        8                              
  44939   EQUAL.II                                      
  44941   JZ             45025                          
  44947   CONST.S        "I have a big s"..54           
  45005   CPDOWNSP       -16, 4                         
  45013   MOVSP          -4                             
  45019   JMP            45025                          
  45025   JMP            52179                          
  45031   CPTOPSP        -8, 4                          
  45039   CONST.I        0                              
  45045   EQUAL.II                                      
  45047   JZ             45099                          
  45053   CONST.S        "Come look at m"..22           
  45079   CPDOWNSP       -16, 4                         
  45087   MOVSP          -4                             
  45093   JMP            45926                          
  45099   NOP                                           
  45101   CPTOPSP        -8, 4                          
  45109   CONST.I        1                              
  45115   EQUAL.II                                      
  45117   JZ             45168                          
  45123   CONST.S        "I\'m looking to"..21          
  45148   CPDOWNSP       -16, 4                         
  45156   MOVSP          -4                             
  45162   JMP            45926                          
  45168   NOP                                           
  45170   CPTOPSP        -8, 4                          
  45178   CONST.I        2                              
  45184   EQUAL.II                                      
  45186   JZ             45255                          
  45192   CONST.S        "Fresh in!  Goo"..39           
  45235   CPDOWNSP       -16, 4                         
  45243   MOVSP          -4                             
  45249   JMP            45926                          
  45255   NOP                                           
  45257   CPTOPSP        -8, 4                          
  45265   CONST.I        3                              
  45271   EQUAL.II                                      
  45273   JZ             45349                          
  45279   CONST.S        "Come one, Come"..46           
  45329   CPDOWNSP       -16, 4                         
  45337   MOVSP          -4                             
  45343   JMP            45926                          
  45349   NOP                                           
  45351   CPTOPSP        -8, 4                          
  45359   CONST.I        4                              
  45365   EQUAL.II                                      
  45367   JZ             45461                          
  45373   CONST.S        "Do you need to"..64           
  45441   CPDOWNSP       -16, 4                         
  45449   MOVSP          -4                             
  45455   JMP            45926                          
  45461   NOP                                           
  45463   CPTOPSP        -8, 4                          
  45471   CONST.I        5                              
  45477   EQUAL.II                                      
  45479   JZ             45604                          
  45485   CONST.S        "Quick! Get the"..95           
  45584   CPDOWNSP       -16, 4                         
  45592   MOVSP          -4                             
  45598   JMP            45926                          
  45604   NOP                                           
  45606   CPTOPSP        -8, 4                          
  45614   CONST.I        6                              
  45620   EQUAL.II                                      
  45622   JZ             45721                          
  45628   CONST.S        "I have money j"..69           
  45701   CPDOWNSP       -16, 4                         
  45709   MOVSP          -4                             
  45715   JMP            45926                          
  45721   NOP                                           
  45723   CPTOPSP        -8, 4                          
  45731   CONST.I        7                              
  45737   EQUAL.II                                      
  45739   JZ             45806                          
  45745   CONST.S        "Buy something "..37           
  45786   CPDOWNSP       -16, 4                         
  45794   MOVSP          -4                             
  45800   JMP            45926                          
  45806   NOP                                           
  45808   CPTOPSP        -8, 4                          
  45816   CONST.I        8                              
  45822   EQUAL.II                                      
  45824   JZ             45926                          
  45830   CONST.S        "Did you forget"..72           
  45906   CPDOWNSP       -16, 4                         
  45914   MOVSP          -4                             
  45920   JMP            45926                          
  45926   JMP            52179                          
  45932   CPTOPSP        -8, 4                          
  45940   CONST.I        0                              
  45946   EQUAL.II                                      
  45948   JZ             46033                          
  45954   CONST.S        "Ode to the poo"..55           
  46013   CPDOWNSP       -16, 4                         
  46021   MOVSP          -4                             
  46027   JMP            47010                          
  46033   NOP                                           
  46035   CPTOPSP        -8, 4                          
  46043   CONST.I        1                              
  46049   EQUAL.II                                      
  46051   JZ             46123                          
  46057   CONST.S        "O\' to travel t"..42          
  46103   CPDOWNSP       -16, 4                         
  46111   MOVSP          -4                             
  46117   JMP            47010                          
  46123   NOP                                           
  46125   CPTOPSP        -8, 4                          
  46133   CONST.I        2                              
  46139   EQUAL.II                                      
  46141   JZ             46255                          
  46147   CONST.S        "Too many words"..84           
  46235   CPDOWNSP       -16, 4                         
  46243   MOVSP          -4                             
  46249   JMP            47010                          
  46255   NOP                                           
  46257   CPTOPSP        -8, 4                          
  46265   CONST.I        3                              
  46271   EQUAL.II                                      
  46273   JZ             46383                          
  46279   CONST.S        "If booglytooso"..80           
  46363   CPDOWNSP       -16, 4                         
  46371   MOVSP          -4                             
  46377   JMP            47010                          
  46383   NOP                                           
  46385   CPTOPSP        -8, 4                          
  46393   CONST.I        4                              
  46399   EQUAL.II                                      
  46401   JZ             46498                          
  46407   CONST.S        "It twas a dark"..67           
  46478   CPDOWNSP       -16, 4                         
  46486   MOVSP          -4                             
  46492   JMP            47010                          
  46498   NOP                                           
  46500   CPTOPSP        -8, 4                          
  46508   CONST.I        5                              
  46514   EQUAL.II                                      
  46516   JZ             46602                          
  46522   CONST.S        "So many storie"..56           
  46582   CPDOWNSP       -16, 4                         
  46590   MOVSP          -4                             
  46596   JMP            47010                          
  46602   NOP                                           
  46604   CPTOPSP        -8, 4                          
  46612   CONST.I        6                              
  46618   EQUAL.II                                      
  46620   JZ             46729                          
  46626   CONST.S        "The orphan dwa"..79           
  46709   CPDOWNSP       -16, 4                         
  46717   MOVSP          -4                             
  46723   JMP            47010                          
  46729   NOP                                           
  46731   CPTOPSP        -8, 4                          
  46739   CONST.I        7                              
  46745   EQUAL.II                                      
  46747   JZ             46897                          
  46753   CONST.S        "Time pursues u"..120          
  46877   CPDOWNSP       -16, 4                         
  46885   MOVSP          -4                             
  46891   JMP            47010                          
  46897   NOP                                           
  46899   CPTOPSP        -8, 4                          
  46907   CONST.I        8                              
  46913   EQUAL.II                                      
  46915   JZ             47010                          
  46921   CONST.S        "A song or two "..65           
  46990   CPDOWNSP       -16, 4                         
  46998   MOVSP          -4                             
  47004   JMP            47010                          
  47010   JMP            52179                          
  47016   CPTOPSP        -8, 4                          
  47024   CONST.I        0                              
  47030   EQUAL.II                                      
  47032   JZ             47087                          
  47038   CONST.S        "Me findem food"..25           
  47067   CPDOWNSP       -16, 4                         
  47075   MOVSP          -4                             
  47081   JMP            47628                          
  47087   NOP                                           
  47089   CPTOPSP        -8, 4                          
  47097   CONST.I        1                              
  47103   EQUAL.II                                      
  47105   JZ             47162                          
  47111   CONST.S        "Me needs me ma"..27           
  47142   CPDOWNSP       -16, 4                         
  47150   MOVSP          -4                             
  47156   JMP            47628                          
  47162   NOP                                           
  47164   CPTOPSP        -8, 4                          
  47172   CONST.I        2                              
  47178   EQUAL.II                                      
  47180   JZ             47234                          
  47186   CONST.S        "Me bash things"..24           
  47214   CPDOWNSP       -16, 4                         
  47222   MOVSP          -4                             
  47228   JMP            47628                          
  47234   NOP                                           
  47236   CPTOPSP        -8, 4                          
  47244   CONST.I        3                              
  47250   EQUAL.II                                      
  47252   JZ             47298                          
  47258   CONST.S        "Smell man fles"..16           
  47278   CPDOWNSP       -16, 4                         
  47286   MOVSP          -4                             
  47292   JMP            47628                          
  47298   NOP                                           
  47300   CPTOPSP        -8, 4                          
  47308   CONST.I        4                              
  47314   EQUAL.II                                      
  47316   JZ             47359                          
  47322   CONST.S        "No like rain."                
  47339   CPDOWNSP       -16, 4                         
  47347   MOVSP          -4                             
  47353   JMP            47628                          
  47359   NOP                                           
  47361   CPTOPSP        -8, 4                          
  47369   CONST.I        5                              
  47375   EQUAL.II                                      
  47377   JZ             47424                          
  47383   CONST.S        "Needs more blo"..17           
  47404   CPDOWNSP       -16, 4                         
  47412   MOVSP          -4                             
  47418   JMP            47628                          
  47424   NOP                                           
  47426   CPTOPSP        -8, 4                          
  47434   CONST.I        6                              
  47440   EQUAL.II                                      
  47442   JZ             47486                          
  47448   CONST.S        "Time for bash."               
  47466   CPDOWNSP       -16, 4                         
  47474   MOVSP          -4                             
  47480   JMP            47628                          
  47486   NOP                                           
  47488   CPTOPSP        -8, 4                          
  47496   CONST.I        7                              
  47502   EQUAL.II                                      
  47504   JZ             47545                          
  47510   CONST.S        "Me say NOW!"                  
  47525   CPDOWNSP       -16, 4                         
  47533   MOVSP          -4                             
  47539   JMP            47628                          
  47545   NOP                                           
  47547   CPTOPSP        -8, 4                          
  47555   CONST.I        8                              
  47561   EQUAL.II                                      
  47563   JZ             47628                          
  47569   CONST.S        "Shiny things g"..35           
  47608   CPDOWNSP       -16, 4                         
  47616   MOVSP          -4                             
  47622   JMP            47628                          
  47628   JMP            52179                          
  47634   CPTOPSP        -8, 4                          
  47642   CONST.I        0                              
  47648   EQUAL.II                                      
  47650   JZ             47712                          
  47656   CONST.S        "I really don\'t"..32          
  47692   CPDOWNSP       -16, 4                         
  47700   MOVSP          -4                             
  47706   JMP            48316                          
  47712   NOP                                           
  47714   CPTOPSP        -8, 4                          
  47722   CONST.I        1                              
  47728   EQUAL.II                                      
  47730   JZ             47780                          
  47736   CONST.S        "Today is depre"..20           
  47760   CPDOWNSP       -16, 4                         
  47768   MOVSP          -4                             
  47774   JMP            48316                          
  47780   NOP                                           
  47782   CPTOPSP        -8, 4                          
  47790   CONST.I        2                              
  47796   EQUAL.II                                      
  47798   JZ             47862                          
  47804   CONST.S        "I think I need"..34           
  47842   CPDOWNSP       -16, 4                         
  47850   MOVSP          -4                             
  47856   JMP            48316                          
  47862   NOP                                           
  47864   CPTOPSP        -8, 4                          
  47872   CONST.I        3                              
  47878   EQUAL.II                                      
  47880   JZ             47931                          
  47886   CONST.S        "I wonder who t"..21           
  47911   CPDOWNSP       -16, 4                         
  47919   MOVSP          -4                             
  47925   JMP            48316                          
  47931   NOP                                           
  47933   CPTOPSP        -8, 4                          
  47941   CONST.I        4                              
  47947   EQUAL.II                                      
  47949   JZ             48036                          
  47955   CONST.S        "Did you hear w"..57           
  48016   CPDOWNSP       -16, 4                         
  48024   MOVSP          -4                             
  48030   JMP            48316                          
  48036   NOP                                           
  48038   CPTOPSP        -8, 4                          
  48046   CONST.I        5                              
  48052   EQUAL.II                                      
  48054   JZ             48112                          
  48060   CONST.S        "My man will su"..28           
  48092   CPDOWNSP       -16, 4                         
  48100   MOVSP          -4                             
  48106   JMP            48316                          
  48112   NOP                                           
  48114   CPTOPSP        -8, 4                          
  48122   CONST.I        6                              
  48128   EQUAL.II                                      
  48130   JZ             48184                          
  48136   CONST.S        "I need some ne"..24           
  48164   CPDOWNSP       -16, 4                         
  48172   MOVSP          -4                             
  48178   JMP            48316                          
  48184   NOP                                           
  48186   CPTOPSP        -8, 4                          
  48194   CONST.I        7                              
  48200   EQUAL.II                                      
  48202   JZ             48253                          
  48208   CONST.S        "It\'s just not "..21          
  48233   CPDOWNSP       -16, 4                         
  48241   MOVSP          -4                             
  48247   JMP            48316                          
  48253   NOP                                           
  48255   CPTOPSP        -8, 4                          
  48263   CONST.I        8                              
  48269   EQUAL.II                                      
  48271   JZ             48316                          
  48277   CONST.S        "Damn the fates"               
  48296   CPDOWNSP       -16, 4                         
  48304   MOVSP          -4                             
  48310   JMP            48316                          
  48316   JMP            52179                          
  48322   CPTOPSP        -8, 4                          
  48330   CONST.I        0                              
  48336   EQUAL.II                                      
  48338   JZ             48398                          
  48344   CONST.S        "Did you see he"..30           
  48378   CPDOWNSP       -16, 4                         
  48386   MOVSP          -4                             
  48392   JMP            49026                          
  48398   NOP                                           
  48400   CPTOPSP        -8, 4                          
  48408   CONST.I        1                              
  48414   EQUAL.II                                      
  48416   JZ             48504                          
  48422   CONST.S        "She has a nice"..58           
  48484   CPDOWNSP       -16, 4                         
  48492   MOVSP          -4                             
  48498   JMP            49026                          
  48504   NOP                                           
  48506   CPTOPSP        -8, 4                          
  48514   CONST.I        2                              
  48520   EQUAL.II                                      
  48522   JZ             48579                          
  48528   CONST.S        "I got a new to"..27           
  48559   CPDOWNSP       -16, 4                         
  48567   MOVSP          -4                             
  48573   JMP            49026                          
  48579   NOP                                           
  48581   CPTOPSP        -8, 4                          
  48589   CONST.I        3                              
  48595   EQUAL.II                                      
  48597   JZ             48653                          
  48603   CONST.S        "Some weather w"..26           
  48633   CPDOWNSP       -16, 4                         
  48641   MOVSP          -4                             
  48647   JMP            49026                          
  48653   NOP                                           
  48655   CPTOPSP        -8, 4                          
  48663   CONST.I        4                              
  48669   EQUAL.II                                      
  48671   JZ             48713                          
  48677   CONST.S        "I hate work."                 
  48693   CPDOWNSP       -16, 4                         
  48701   MOVSP          -4                             
  48707   JMP            49026                          
  48713   NOP                                           
  48715   CPTOPSP        -8, 4                          
  48723   CONST.I        5                              
  48729   EQUAL.II                                      
  48731   JZ             48786                          
  48737   CONST.S        "I bet I can be"..25           
  48766   CPDOWNSP       -16, 4                         
  48774   MOVSP          -4                             
  48780   JMP            49026                          
  48786   NOP                                           
  48788   CPTOPSP        -8, 4                          
  48796   CONST.I        6                              
  48802   EQUAL.II                                      
  48804   JZ             48851                          
  48810   CONST.S        "No pain, no ga"..17           
  48831   CPDOWNSP       -16, 4                         
  48839   MOVSP          -4                             
  48845   JMP            49026                          
  48851   NOP                                           
  48853   CPTOPSP        -8, 4                          
  48861   CONST.I        7                              
  48867   EQUAL.II                                      
  48869   JZ             48936                          
  48875   CONST.S        "A fool and his"..37           
  48916   CPDOWNSP       -16, 4                         
  48924   MOVSP          -4                             
  48930   JMP            49026                          
  48936   NOP                                           
  48938   CPTOPSP        -8, 4                          
  48946   CONST.I        8                              
  48952   EQUAL.II                                      
  48954   JZ             49026                          
  48960   CONST.S        "If it don\'t hu"..42          
  49006   CPDOWNSP       -16, 4                         
  49014   MOVSP          -4                             
  49020   JMP            49026                          
  49026   JMP            52179                          
  49032   CPTOPSP        -8, 4                          
  49040   CONST.I        0                              
  49046   EQUAL.II                                      
  49048   JZ             49125                          
  49054   CONST.S        "A well placed "..47           
  49105   CPDOWNSP       -16, 4                         
  49113   MOVSP          -4                             
  49119   JMP            49880                          
  49125   NOP                                           
  49127   CPTOPSP        -8, 4                          
  49135   CONST.I        1                              
  49141   EQUAL.II                                      
  49143   JZ             49216                          
  49149   CONST.S        "What spell wou"..43           
  49196   CPDOWNSP       -16, 4                         
  49204   MOVSP          -4                             
  49210   JMP            49880                          
  49216   NOP                                           
  49218   CPTOPSP        -8, 4                          
  49226   CONST.I        2                              
  49232   EQUAL.II                                      
  49234   JZ             49301                          
  49240   CONST.S        "I almost am do"..37           
  49281   CPDOWNSP       -16, 4                         
  49289   MOVSP          -4                             
  49295   JMP            49880                          
  49301   NOP                                           
  49303   CPTOPSP        -8, 4                          
  49311   CONST.I        3                              
  49317   EQUAL.II                                      
  49319   JZ             49389                          
  49325   CONST.S        "What do I NEED"..40           
  49369   CPDOWNSP       -16, 4                         
  49377   MOVSP          -4                             
  49383   JMP            49880                          
  49389   NOP                                           
  49391   CPTOPSP        -8, 4                          
  49399   CONST.I        4                              
  49405   EQUAL.II                                      
  49407   JZ             49470                          
  49413   CONST.S        "The usual spel"..33           
  49450   CPDOWNSP       -16, 4                         
  49458   MOVSP          -4                             
  49464   JMP            49880                          
  49470   NOP                                           
  49472   CPTOPSP        -8, 4                          
  49480   CONST.I        5                              
  49486   EQUAL.II                                      
  49488   JZ             49581                          
  49494   CONST.S        "...and then I "..63           
  49561   CPDOWNSP       -16, 4                         
  49569   MOVSP          -4                             
  49575   JMP            49880                          
  49581   NOP                                           
  49583   CPTOPSP        -8, 4                          
  49591   CONST.I        6                              
  49597   EQUAL.II                                      
  49599   JZ             49699                          
  49605   CONST.S        "...the explosi"..70           
  49679   CPDOWNSP       -16, 4                         
  49687   MOVSP          -4                             
  49693   JMP            49880                          
  49699   NOP                                           
  49701   CPTOPSP        -8, 4                          
  49709   CONST.I        7                              
  49715   EQUAL.II                                      
  49717   JZ             49777                          
  49723   CONST.S        "It worked last"..30           
  49757   CPDOWNSP       -16, 4                         
  49765   MOVSP          -4                             
  49771   JMP            49880                          
  49777   NOP                                           
  49779   CPTOPSP        -8, 4                          
  49787   CONST.I        8                              
  49793   EQUAL.II                                      
  49795   JZ             49880                          
  49801   CONST.S        "I\'m not sure t"..55          
  49860   CPDOWNSP       -16, 4                         
  49868   MOVSP          -4                             
  49874   JMP            49880                          
  49880   JMP            52179                          
  49886   CPTOPSP        -8, 4                          
  49894   CONST.I        0                              
  49900   EQUAL.II                                      
  49902   JZ             49967                          
  49908   CONST.S        "and so what is"..35           
  49947   CPDOWNSP       -16, 4                         
  49955   MOVSP          -4                             
  49961   JMP            50680                          
  49967   NOP                                           
  49969   CPTOPSP        -8, 4                          
  49977   CONST.I        1                              
  49983   EQUAL.II                                      
  49985   JZ             50064                          
  49991   CONST.S        "...does not pr"..49           
  50044   CPDOWNSP       -16, 4                         
  50052   MOVSP          -4                             
  50058   JMP            50680                          
  50064   NOP                                           
  50066   CPTOPSP        -8, 4                          
  50074   CONST.I        2                              
  50080   EQUAL.II                                      
  50082   JZ             50156                          
  50088   CONST.S        "Yes, but that "..44           
  50136   CPDOWNSP       -16, 4                         
  50144   MOVSP          -4                             
  50150   JMP            50680                          
  50156   NOP                                           
  50158   CPTOPSP        -8, 4                          
  50166   CONST.I        3                              
  50172   EQUAL.II                                      
  50174   JZ             50264                          
  50180   CONST.S        "For the love o"..60           
  50244   CPDOWNSP       -16, 4                         
  50252   MOVSP          -4                             
  50258   JMP            50680                          
  50264   NOP                                           
  50266   CPTOPSP        -8, 4                          
  50274   CONST.I        4                              
  50280   EQUAL.II                                      
  50282   JZ             50349                          
  50288   CONST.S        "I\'m telling yo"..37          
  50329   CPDOWNSP       -16, 4                         
  50337   MOVSP          -4                             
  50343   JMP            50680                          
  50349   NOP                                           
  50351   CPTOPSP        -8, 4                          
  50359   CONST.I        5                              
  50365   EQUAL.II                                      
  50367   JZ             50434                          
  50373   CONST.S        "How can you as"..37           
  50414   CPDOWNSP       -16, 4                         
  50422   MOVSP          -4                             
  50428   JMP            50680                          
  50434   NOP                                           
  50436   CPTOPSP        -8, 4                          
  50444   CONST.I        6                              
  50450   EQUAL.II                                      
  50452   JZ             50526                          
  50458   CONST.S        "That is blasph"..44           
  50506   CPDOWNSP       -16, 4                         
  50514   MOVSP          -4                             
  50520   JMP            50680                          
  50526   NOP                                           
  50528   CPTOPSP        -8, 4                          
  50536   CONST.I        7                              
  50542   EQUAL.II                                      
  50544   JZ             50603                          
  50550   CONST.S        "...might be th"..29           
  50583   CPDOWNSP       -16, 4                         
  50591   MOVSP          -4                             
  50597   JMP            50680                          
  50603   NOP                                           
  50605   CPTOPSP        -8, 4                          
  50613   CONST.I        8                              
  50619   EQUAL.II                                      
  50621   JZ             50680                          
  50627   CONST.S        "...could of be"..29           
  50660   CPDOWNSP       -16, 4                         
  50668   MOVSP          -4                             
  50674   JMP            50680                          
  50680   JMP            52179                          
  50686   CPTOPSP        -8, 4                          
  50694   CONST.I        0                              
  50700   EQUAL.II                                      
  50702   JZ             50765                          
  50708   CONST.S        "What do you th"..33           
  50745   CPDOWNSP       -16, 4                         
  50753   MOVSP          -4                             
  50759   JMP            51349                          
  50765   NOP                                           
  50767   CPTOPSP        -8, 4                          
  50775   CONST.I        1                              
  50781   EQUAL.II                                      
  50783   JZ             50849                          
  50789   CONST.S        "I don\'t give i"..36          
  50829   CPDOWNSP       -16, 4                         
  50837   MOVSP          -4                             
  50843   JMP            51349                          
  50849   NOP                                           
  50851   CPTOPSP        -8, 4                          
  50859   CONST.I        2                              
  50865   EQUAL.II                                      
  50867   JZ             50919                          
  50873   CONST.S        "How has your d"..22           
  50899   CPDOWNSP       -16, 4                         
  50907   MOVSP          -4                             
  50913   JMP            51349                          
  50919   NOP                                           
  50921   CPTOPSP        -8, 4                          
  50929   CONST.I        3                              
  50935   EQUAL.II                                      
  50937   JZ             50985                          
  50943   CONST.S        "The same as us"..18           
  50965   CPDOWNSP       -16, 4                         
  50973   MOVSP          -4                             
  50979   JMP            51349                          
  50985   NOP                                           
  50987   CPTOPSP        -8, 4                          
  50995   CONST.I        4                              
  51001   EQUAL.II                                      
  51003   JZ             51064                          
  51009   CONST.S        "That\'s what sh"..31          
  51044   CPDOWNSP       -16, 4                         
  51052   MOVSP          -4                             
  51058   JMP            51349                          
  51064   NOP                                           
  51066   CPTOPSP        -8, 4                          
  51074   CONST.I        5                              
  51080   EQUAL.II                                      
  51082   JZ             51125                          
  51088   CONST.S        "I don\'t know."               
  51105   CPDOWNSP       -16, 4                         
  51113   MOVSP          -4                             
  51119   JMP            51349                          
  51125   NOP                                           
  51127   CPTOPSP        -8, 4                          
  51135   CONST.I        6                              
  51141   EQUAL.II                                      
  51143   JZ             51204                          
  51149   CONST.S        "You win some. "..31           
  51184   CPDOWNSP       -16, 4                         
  51192   MOVSP          -4                             
  51198   JMP            51349                          
  51204   NOP                                           
  51206   CPTOPSP        -8, 4                          
  51214   CONST.I        7                              
  51220   EQUAL.II                                      
  51222   JZ             51275                          
  51228   CONST.S        "What did they "..23           
  51255   CPDOWNSP       -16, 4                         
  51263   MOVSP          -4                             
  51269   JMP            51349                          
  51275   NOP                                           
  51277   CPTOPSP        -8, 4                          
  51285   CONST.I        8                              
  51291   EQUAL.II                                      
  51293   JZ             51349                          
  51299   CONST.S        "I think someth"..26           
  51329   CPDOWNSP       -16, 4                         
  51337   MOVSP          -4                             
  51343   JMP            51349                          
  51349   JMP            52179                          
  51355   CPTOPSP        -8, 4                          
  51363   CONST.I        0                              
  51369   EQUAL.II                                      
  51371   JZ             51431                          
  51377   CONST.S        "Thisss sho\' is"..30          
  51411   CPDOWNSP       -16, 4                         
  51419   MOVSP          -4                             
  51425   JMP            52167                          
  51431   NOP                                           
  51433   CPTOPSP        -8, 4                          
  51441   CONST.I        1                              
  51447   EQUAL.II                                      
  51449   JZ             51526                          
  51455   CONST.S        "One moresss dr"..47           
  51506   CPDOWNSP       -16, 4                         
  51514   MOVSP          -4                             
  51520   JMP            52167                          
  51526   NOP                                           
  51528   CPTOPSP        -8, 4                          
  51536   CONST.I        2                              
  51542   EQUAL.II                                      
  51544   JZ             51621                          
  51550   CONST.S        "Thatsss a migh"..47           
  51601   CPDOWNSP       -16, 4                         
  51609   MOVSP          -4                             
  51615   JMP            52167                          
  51621   NOP                                           
  51623   CPTOPSP        -8, 4                          
  51631   CONST.I        3                              
  51637   EQUAL.II                                      
  51639   JZ             51692                          
  51645   CONST.S        "Who took my dr"..23           
  51672   CPDOWNSP       -16, 4                         
  51680   MOVSP          -4                             
  51686   JMP            52167                          
  51692   NOP                                           
  51694   CPTOPSP        -8, 4                          
  51702   CONST.I        4                              
  51708   EQUAL.II                                      
  51710   JZ             51771                          
  51716   CONST.S        "Itsss a bad da"..31           
  51751   CPDOWNSP       -16, 4                         
  51759   MOVSP          -4                             
  51765   JMP            52167                          
  51771   NOP                                           
  51773   CPTOPSP        -8, 4                          
  51781   CONST.I        5                              
  51787   EQUAL.II                                      
  51789   JZ             51878                          
  51795   CONST.S        "[SINGING] Gran"..59           
  51858   CPDOWNSP       -16, 4                         
  51866   MOVSP          -4                             
  51872   JMP            52167                          
  51878   NOP                                           
  51880   CPTOPSP        -8, 4                          
  51888   CONST.I        6                              
  51894   EQUAL.II                                      
  51896   JZ             51964                          
  51902   CONST.S        "My bottle look"..38           
  51944   CPDOWNSP       -16, 4                         
  51952   MOVSP          -4                             
  51958   JMP            52167                          
  51964   NOP                                           
  51966   CPTOPSP        -8, 4                          
  51974   CONST.I        7                              
  51980   EQUAL.II                                      
  51982   JZ             52077                          
  51988   CONST.S        "Spirits is the"..65           
  52057   CPDOWNSP       -16, 4                         
  52065   MOVSP          -4                             
  52071   JMP            52167                          
  52077   NOP                                           
  52079   CPTOPSP        -8, 4                          
  52087   CONST.I        8                              
  52093   EQUAL.II                                      
  52095   JZ             52167                          
  52101   CONST.S        "Uggghhhh... I "..42           
  52147   CPDOWNSP       -16, 4                         
  52155   MOVSP          -4                             
  52161   JMP            52167                          
  52167   JMP            52179                          
  52173   JMP            52179                          
  52179   MOVSP          -4                             
  52185   CONST.I        0                              
  52191   CPTOPSP        -12, 4                         
  52199   ACTION         ActionSpeakString              
  52204   MOVSP          -8                             
  52210   MOVSP          -4                             
  52216   RET                                           
  52218   CONST.O        0x00000000                     
  52224   ACTION         GetMaxHitPoints                
  52229   CONST.O        0x00000000                     
  52235   ACTION         GetCurrentHitPoints            
  52240   GT.II                                         
  52242   JZ             52336                          
  52248   RSADD.E0                                      
  52250   CONST.O        0x00000000                     
  52256   ACTION         GetMaxHitPoints                
  52261   CONST.O        0x00000000                     
  52267   ACTION         GetCurrentHitPoints            
  52272   SUB.II                                        
  52274   ACTION         EffectHeal                     
  52279   CPDOWNSP       -8, 4                          
  52287   MOVSP          -4                             
  52293   CONST.F        1                              
  52299   CONST.O        0x00000000                     
  52305   CPTOPSP        -12, 4                         
  52313   CONST.I        0                              
  52319   ACTION         ApplyEffectToObject            
  52324   MOVSP          -4                             
  52330   JMP            52336                          
  52336   RET                                           
  52338   CONST.O        0x00000000                     
  52344   CONST.I        15                             
  52350   ACTION         GetHasSkill                    
  52355   CONST.I        1                              
  52361   EQUAL.II                                      
  52363   JZ             55107                          
  52369   RSADD.O                                       
  52371   CONST.S        "NW_IT_TRAP035"                
  52388   CONST.O        0x00000000                     
  52394   ACTION         GetItemPossessedBy             
  52399   CPDOWNSP       -8, 4                          
  52407   MOVSP          -4                             
  52413   RSADD.O                                       
  52415   CONST.I        1                              
  52421   CONST.O        0x00000000                     
  52427   CONST.S        "NPC_TRAP_POINT"               
  52445   ACTION         GetNearestObjectByTag          
  52450   CPDOWNSP       -8, 4                          
  52458   MOVSP          -4                             
  52464   RSADD.I                                       
  52466   CONST.I        35                             
  52472   CPDOWNSP       -8, 4                          
  52480   MOVSP          -4                             
  52486   RSADD.E2                                      
  52488   CPTOPSP        -12, 4                         
  52496   ACTION         GetLocation                    
  52501   CPDOWNSP       -8, 4                          
  52509   MOVSP          -4                             
  52515   RSADD.S                                       
  52517   RSADD.O                                       
  52519   CONST.O        0x00000000                     
  52525   ACTION         GetArea                        
  52530   CPDOWNSP       -8, 4                          
  52538   MOVSP          -4                             
  52544   RSADD.O                                       
  52546   RSADD.I                                       
  52548   RSADD.I                                       
  52550   RSADD.I                                       
  52552   RSADD.I                                       
  52554   RSADD.I                                       
  52556   RSADD.S                                       
  52558   RSADD.S                                       
  52560   RSADD.S                                       
  52562   CPTOPSP        -52, 4                         
  52570   CONST.I        1                              
  52576   GT.II                                         
  52578   CPTOPSP        -4, 4                          
  52586   JZ             52610                          
  52592   CPTOPSP        -64, 4                         
  52600   CONST.O        0x00000001                     
  52606   EQUAL.OO                                      
  52608   LOGAND.II                                     
  52610   JZ             52815                          
  52616   CPTOPSP        -52, 4                         
  52624   DECSP.I        -56                            
  52630   MOVSP          -4                             
  52636   CONST.S        "NW_IT_TRAP0"                  
  52651   CPDOWNSP       -48, 4                         
  52659   MOVSP          -4                             
  52665   CPTOPSP        -52, 4                         
  52673   CONST.I        9                              
  52679   GT.II                                         
  52681   JZ             52730                          
  52687   CPTOPSP        -44, 4                         
  52695   CPTOPSP        -56, 4                         
  52703   ACTION         IntToString                    
  52708   ADD.SS                                        
  52710   CPDOWNSP       -48, 4                         
  52718   MOVSP          -4                             
  52724   JMP            52776                          
  52730   NOP                                           
  52732   CPTOPSP        -44, 4                         
  52740   CONST.S        "0"                            
  52745   ADD.SS                                        
  52747   CPTOPSP        -56, 4                         
  52755   ACTION         IntToString                    
  52760   ADD.SS                                        
  52762   CPDOWNSP       -48, 4                         
  52770   MOVSP          -4                             
  52776   CPTOPSP        -44, 4                         
  52784   CONST.O        0x00000000                     
  52790   ACTION         GetItemPossessedBy             
  52795   CPDOWNSP       -64, 4                         
  52803   MOVSP          -4                             
  52809   JMP            52562                          
  52815   CPTOPSP        -60, 4                         
  52823   CONST.O        0x00000001                     
  52829   EQUAL.OO                                      
  52831   JZ             53115                          
  52837   CPTOPBP        -24, 4                         
  52845   CONST.I        0                              
  52851   GT.II                                         
  52853   JZ             53109                          
  52859   CONST.I        1                              
  52865   CPDOWNSP       -56, 4                         
  52873   MOVSP          -4                             
  52879   CONST.S        "NPCACT_TRAP_1"                
  52896   CPDOWNSP       -48, 4                         
  52904   MOVSP          -4                             
  52910   CPTOPSP        -44, 4                         
  52918   CONST.O        0x00000000                     
  52924   ACTION         GetItemPossessedBy             
  52929   CPDOWNSP       -64, 4                         
  52937   MOVSP          -4                             
  52943   CPTOPSP        -60, 4                         
  52951   CONST.O        0x00000001                     
  52957   EQUAL.OO                                      
  52959   CPTOPSP        -4, 4                          
  52967   JZ             52993                          
  52973   CPTOPSP        -56, 4                         
  52981   CPTOPBP        -24, 4                         
  52989   LT.II                                         
  52991   LOGAND.II                                     
  52993   JZ             53103                          
  52999   CPTOPSP        -52, 4                         
  53007   INCSP.I        -56                            
  53013   MOVSP          -4                             
  53019   CONST.S        "NPCACT_TRAP_"                 
  53035   CPTOPSP        -56, 4                         
  53043   ACTION         IntToString                    
  53048   ADD.SS                                        
  53050   CPDOWNSP       -48, 4                         
  53058   MOVSP          -4                             
  53064   CPTOPSP        -44, 4                         
  53072   CONST.O        0x00000000                     
  53078   ACTION         GetItemPossessedBy             
  53083   CPDOWNSP       -64, 4                         
  53091   MOVSP          -4                             
  53097   JMP            52943                          
  53103   JMP            53109                          
  53109   JMP            53115                          
  53115   CPTOPSP        -60, 4                         
  53123   CONST.O        0x00000001                     
  53129   NEQUAL.OO                                     
  53131   CPTOPSP        -4, 4                          
  53139   JZ             53163                          
  53145   CPTOPSP        -60, 4                         
  53153   CONST.O        0x00000001                     
  53159   NEQUAL.OO                                     
  53161   LOGAND.II                                     
  53163   JZ             55095                          
  53169   CONST.F        30                             
  53175   CONST.F        0.5                            
  53181   CONST.I        0                              
  53187   CPTOPSP        -68, 4                         
  53195   ACTION         ActionForceMoveToObject        
  53200   CONST.F        4                              
  53206   CONST.F        1                              
  53212   CONST.I        12                             
  53218   ACTION         ActionPlayAnimation            
  53223   STORESTATE.E0  60, 60                         
  53233   JMP            53258                          
  53239   CONST.O        0x00000000                     
  53245   CONST.I        42                             
  53251   ACTION         PlayVoiceChat                  
  53256   RET                                           
  53258   ACTION         ActionDoCommand                
  53263   CONST.S        ""                             
  53267   CONST.I        0                              
  53273   CPTOPSP        -56, 4                         
  53281   CONST.S        "npcact_trap_in"..17           
  53302   CONST.I        64                             
  53308   ACTION         CreateObject                   
  53313   CPDOWNSP       -40, 4                         
  53321   MOVSP          -4                             
  53327   CPTOPSP        -36, 4                         
  53335   CONST.O        0x00000001                     
  53341   EQUAL.OO                                      
  53343   JZ             53402                          
  53349   CONST.I        0                              
  53355   CONST.S        "Humphhhh... my"..32           
  53391   ACTION         ActionSpeakString              
  53396   JMP            55089                          
  53402   NOP                                           
  53404   CONST.S        "nNPCACTTraps"                 
  53420   CPTOPSP        -44, 4                         
  53428   ACTION         GetLocalInt                    
  53433   CPDOWNSP       -36, 4                         
  53441   MOVSP          -4                             
  53447   CPTOPSP        -32, 4                         
  53455   INCSP.I        -36                            
  53461   MOVSP          -4                             
  53467   CPTOPSP        -32, 4                         
  53475   CONST.S        "nNPCACTTraps"                 
  53491   CPTOPSP        -48, 4                         
  53499   ACTION         SetLocalInt                    
  53504   CONST.I        0                              
  53510   CPTOPSP        -60, 4                         
  53518   ACTION         GetName                        
  53523   CPDOWNSP       -8, 4                          
  53531   MOVSP          -4                             
  53537   CONST.I        1                              
  53543   CPTOPSP        -8, 4                          
  53551   ACTION         GetStringLeft                  
  53556   CONST.S        "."                            
  53561   NEQUAL.SS                                     
  53563   CPTOPSP        -4, 4                          
  53571   JZ             53600                          
  53577   CPTOPSP        -8, 4                          
  53585   ACTION         GetStringLength                
  53590   CONST.I        0                              
  53596   GT.II                                         
  53598   LOGAND.II                                     
  53600   JZ             53703                          
  53606   CPTOPSP        -8, 4                          
  53614   CONST.I        1                              
  53620   CPTOPSP        -12, 4                         
  53628   ACTION         GetStringLeft                  
  53633   ADD.SS                                        
  53635   CPDOWNSP       -12, 4                         
  53643   MOVSP          -4                             
  53649   CPTOPSP        -4, 4                          
  53657   ACTION         GetStringLength                
  53662   CONST.I        1                              
  53668   SUB.II                                        
  53670   CPTOPSP        -8, 4                          
  53678   ACTION         GetStringRight                 
  53683   CPDOWNSP       -8, 4                          
  53691   MOVSP          -4                             
  53697   JMP            53537                          
  53703   CONST.I        1                              
  53709   CPTOPSP        -8, 4                          
  53717   ACTION         GetStringLeft                  
  53722   CONST.S        "."                            
  53727   EQUAL.SS                                      
  53729   JZ             53789                          
  53735   CPTOPSP        -4, 4                          
  53743   ACTION         GetStringLength                
  53748   CONST.I        1                              
  53754   SUB.II                                        
  53756   CPTOPSP        -8, 4                          
  53764   ACTION         GetStringRight                 
  53769   CPDOWNSP       -8, 4                          
  53777   MOVSP          -4                             
  53783   JMP            53789                          
  53789   CPTOPSP        -8, 4                          
  53797   ACTION         StringToInt                    
  53802   CPDOWNSP       -32, 4                         
  53810   MOVSP          -4                             
  53816   CONST.S        ""                             
  53820   CPDOWNSP       -12, 4                         
  53828   MOVSP          -4                             
  53834   CONST.I        1                              
  53840   CPTOPSP        -8, 4                          
  53848   ACTION         GetStringLeft                  
  53853   CONST.S        "."                            
  53858   NEQUAL.SS                                     
  53860   CPTOPSP        -4, 4                          
  53868   JZ             53897                          
  53874   CPTOPSP        -8, 4                          
  53882   ACTION         GetStringLength                
  53887   CONST.I        0                              
  53893   GT.II                                         
  53895   LOGAND.II                                     
  53897   JZ             54000                          
  53903   CPTOPSP        -8, 4                          
  53911   CONST.I        1                              
  53917   CPTOPSP        -12, 4                         
  53925   ACTION         GetStringLeft                  
  53930   ADD.SS                                        
  53932   CPDOWNSP       -12, 4                         
  53940   MOVSP          -4                             
  53946   CPTOPSP        -4, 4                          
  53954   ACTION         GetStringLength                
  53959   CONST.I        1                              
  53965   SUB.II                                        
  53967   CPTOPSP        -8, 4                          
  53975   ACTION         GetStringRight                 
  53980   CPDOWNSP       -8, 4                          
  53988   MOVSP          -4                             
  53994   JMP            53834                          
  54000   CONST.I        1                              
  54006   CPTOPSP        -8, 4                          
  54014   ACTION         GetStringLeft                  
  54019   CONST.S        "."                            
  54024   EQUAL.SS                                      
  54026   JZ             54086                          
  54032   CPTOPSP        -4, 4                          
  54040   ACTION         GetStringLength                
  54045   CONST.I        1                              
  54051   SUB.II                                        
  54053   CPTOPSP        -8, 4                          
  54061   ACTION         GetStringRight                 
  54066   CPDOWNSP       -8, 4                          
  54074   MOVSP          -4                             
  54080   JMP            54086                          
  54086   CPTOPSP        -8, 4                          
  54094   ACTION         StringToInt                    
  54099   CPDOWNSP       -28, 4                         
  54107   MOVSP          -4                             
  54113   CONST.S        ""                             
  54117   CPDOWNSP       -12, 4                         
  54125   MOVSP          -4                             
  54131   CONST.I        1                              
  54137   CPTOPSP        -8, 4                          
  54145   ACTION         GetStringLeft                  
  54150   CONST.S        "."                            
  54155   NEQUAL.SS                                     
  54157   CPTOPSP        -4, 4                          
  54165   JZ             54194                          
  54171   CPTOPSP        -8, 4                          
  54179   ACTION         GetStringLength                
  54184   CONST.I        0                              
  54190   GT.II                                         
  54192   LOGAND.II                                     
  54194   JZ             54297                          
  54200   CPTOPSP        -8, 4                          
  54208   CONST.I        1                              
  54214   CPTOPSP        -12, 4                         
  54222   ACTION         GetStringLeft                  
  54227   ADD.SS                                        
  54229   CPDOWNSP       -12, 4                         
  54237   MOVSP          -4                             
  54243   CPTOPSP        -4, 4                          
  54251   ACTION         GetStringLength                
  54256   CONST.I        1                              
  54262   SUB.II                                        
  54264   CPTOPSP        -8, 4                          
  54272   ACTION         GetStringRight                 
  54277   CPDOWNSP       -8, 4                          
  54285   MOVSP          -4                             
  54291   JMP            54131                          
  54297   CONST.I        1                              
  54303   CPTOPSP        -8, 4                          
  54311   ACTION         GetStringLeft                  
  54316   CONST.S        "."                            
  54321   EQUAL.SS                                      
  54323   JZ             54383                          
  54329   CPTOPSP        -4, 4                          
  54337   ACTION         GetStringLength                
  54342   CONST.I        1                              
  54348   SUB.II                                        
  54350   CPTOPSP        -8, 4                          
  54358   ACTION         GetStringRight                 
  54363   CPDOWNSP       -8, 4                          
  54371   MOVSP          -4                             
  54377   JMP            54383                          
  54383   CPTOPSP        -8, 4                          
  54391   ACTION         StringToInt                    
  54396   CPDOWNSP       -24, 4                         
  54404   MOVSP          -4                             
  54410   CONST.I        1                              
  54416   CPTOPSP        -8, 4                          
  54424   ACTION         GetStringLeft                  
  54429   CONST.S        "."                            
  54434   NEQUAL.SS                                     
  54436   CPTOPSP        -4, 4                          
  54444   JZ             54473                          
  54450   CPTOPSP        -8, 4                          
  54458   ACTION         GetStringLength                
  54463   CONST.I        0                              
  54469   GT.II                                         
  54471   LOGAND.II                                     
  54473   JZ             54576                          
  54479   CPTOPSP        -8, 4                          
  54487   CONST.I        1                              
  54493   CPTOPSP        -12, 4                         
  54501   ACTION         GetStringLeft                  
  54506   ADD.SS                                        
  54508   CPDOWNSP       -12, 4                         
  54516   MOVSP          -4                             
  54522   CPTOPSP        -4, 4                          
  54530   ACTION         GetStringLength                
  54535   CONST.I        1                              
  54541   SUB.II                                        
  54543   CPTOPSP        -8, 4                          
  54551   ACTION         GetStringRight                 
  54556   CPDOWNSP       -8, 4                          
  54564   MOVSP          -4                             
  54570   JMP            54410                          
  54576   CONST.I        1                              
  54582   CPTOPSP        -8, 4                          
  54590   ACTION         GetStringLeft                  
  54595   CONST.S        "."                            
  54600   EQUAL.SS                                      
  54602   JZ             54662                          
  54608   CPTOPSP        -4, 4                          
  54616   ACTION         GetStringLength                
  54621   CONST.I        1                              
  54627   SUB.II                                        
  54629   CPTOPSP        -8, 4                          
  54637   ACTION         GetStringRight                 
  54642   CPDOWNSP       -8, 4                          
  54650   MOVSP          -4                             
  54656   JMP            54662                          
  54662   CPTOPSP        -8, 4                          
  54670   ACTION         StringToInt                    
  54675   CPDOWNSP       -20, 4                         
  54683   MOVSP          -4                             
  54689   CPTOPSP        -4, 4                          
  54697   CPDOWNSP       -16, 4                         
  54705   MOVSP          -4                             
  54711   CPTOPSP        -28, 4                         
  54719   CONST.S        "nRadius"                      
  54730   CPTOPSP        -44, 4                         
  54738   ACTION         SetLocalInt                    
  54743   CPTOPSP        -24, 4                         
  54751   CONST.S        "nDetect"                      
  54762   CPTOPSP        -44, 4                         
  54770   ACTION         SetLocalInt                    
  54775   CPTOPSP        -20, 4                         
  54783   CONST.S        "nDisarm"                      
  54794   CPTOPSP        -44, 4                         
  54802   ACTION         SetLocalInt                    
  54807   CPTOPSP        -16, 4                         
  54815   CONST.S        "nSingleFire"                  
  54830   CPTOPSP        -44, 4                         
  54838   ACTION         SetLocalInt                    
  54843   CPTOPSP        -12, 4                         
  54851   CONST.S        "DEFAULT"                      
  54862   NEQUAL.SS                                     
  54864   JZ             54908                          
  54870   CPTOPSP        -12, 4                         
  54878   CONST.S        "sScript"                      
  54889   CPTOPSP        -44, 4                         
  54897   ACTION         SetLocalString                 
  54902   JMP            55070                          
  54908   NOP                                           
  54910   CPTOPSP        -60, 4                         
  54918   ACTION         GetTag                         
  54923   CPDOWNSP       -12, 4                         
  54931   MOVSP          -4                             
  54937   CPTOPSP        -8, 4                          
  54945   ACTION         GetStringLength                
  54950   CONST.I        9                              
  54956   GT.II                                         
  54958   JZ             55003                          
  54964   CONST.I        9                              
  54970   CPTOPSP        -12, 4                         
  54978   ACTION         GetStringRight                 
  54983   CPDOWNSP       -12, 4                         
  54991   MOVSP          -4                             
  54997   JMP            55003                          
  55003   CONST.S        "DOTRAP_"                      
  55014   CPTOPSP        -12, 4                         
  55022   ADD.SS                                        
  55024   CPDOWNSP       -16, 4                         
  55032   MOVSP          -4                             
  55038   CPTOPSP        -12, 4                         
  55046   CONST.S        "sScript"                      
  55057   CPTOPSP        -44, 4                         
  55065   ACTION         SetLocalString                 
  55070   CONST.F        0                              
  55076   CPTOPSP        -64, 4                         
  55084   ACTION         DestroyObject                  
  55089   JMP            55095                          
  55095   MOVSP          -60                            
  55101   JMP            55107                          
  55107   RET                                           
  55109   CONST.O        0x00000000                     
  55115   CONST.I        2                              
  55121   ACTION         GetHasSkill                    
  55126   CONST.I        1                              
  55132   EQUAL.II                                      
  55134   JZ             56002                          
  55140   RSADD.O                                       
  55142   CONST.I        1                              
  55148   CONST.O        0x00000000                     
  55154   CONST.S        "npcact_trap_in"..17           
  55175   ACTION         GetNearestObjectByTag          
  55180   CPDOWNSP       -8, 4                          
  55188   MOVSP          -4                             
  55194   CPTOPSP        -4, 4                          
  55202   CONST.O        0x00000001                     
  55208   NEQUAL.OO                                     
  55210   JZ             55990                          
  55216   RSADD.I                                       
  55218   CONST.S        "nDisarm"                      
  55229   CPTOPSP        -12, 4                         
  55237   ACTION         GetLocalInt                    
  55242   CPDOWNSP       -8, 4                          
  55250   MOVSP          -4                             
  55256   RSADD.I                                       
  55258   CONST.S        "nRadius"                      
  55269   CPTOPSP        -16, 4                         
  55277   ACTION         GetLocalInt                    
  55282   CPDOWNSP       -8, 4                          
  55290   MOVSP          -4                             
  55296   RSADD.F                                       
  55298   CPTOPSP        -16, 4                         
  55306   CONST.O        0x00000000                     
  55312   ACTION         GetDistanceBetween             
  55317   CPDOWNSP       -8, 4                          
  55325   MOVSP          -4                             
  55331   RSADD.I                                       
  55333   CPTOPSP        -8, 4                          
  55341   ACTION         FloatToInt                     
  55346   CPDOWNSP       -8, 4                          
  55354   MOVSP          -4                             
  55360   CPTOPSP        -4, 4                          
  55368   CPTOPSP        -16, 4                         
  55376   CONST.I        2                              
  55382   MUL.II                                        
  55384   LT.II                                         
  55386   CPTOPSP        -4, 4                          
  55394   JZ             55420                          
  55400   CPTOPSP        -8, 4                          
  55408   CPTOPSP        -20, 4                         
  55416   GT.II                                         
  55418   LOGAND.II                                     
  55420   JZ             55978                          
  55426   CPTOPSP        -4, 4                          
  55434   CPTOPSP        -16, 4                         
  55442   SUB.II                                        
  55444   ACTION         IntToFloat                     
  55449   CPDOWNSP       -12, 4                         
  55457   MOVSP          -4                             
  55463   CPTOPSP        -8, 4                          
  55471   CONST.F        1                              
  55477   ADD.FF                                        
  55479   CPDOWNSP       -12, 4                         
  55487   MOVSP          -4                             
  55493   CPTOPSP        -8, 4                          
  55501   CONST.I        0                              
  55507   CPTOPSP        -28, 4                         
  55515   ACTION         ActionMoveToObject             
  55520   CONST.F        5                              
  55526   CONST.F        1                              
  55532   CONST.I        12                             
  55538   ACTION         ActionPlayAnimation            
  55543   RSADD.I                                       
  55545   CONST.I        1                              
  55551   ACTION         d20                            
  55556   CONST.I        0                              
  55562   CONST.O        0x00000000                     
  55568   CONST.I        2                              
  55574   ACTION         GetSkillRank                   
  55579   ADD.II                                        
  55581   CPDOWNSP       -8, 4                          
  55589   MOVSP          -4                             
  55595   CPTOPSP        -4, 4                          
  55603   CPTOPSP        -24, 4                         
  55611   GEQ.II                                        
  55613   JZ             55791                          
  55619   CONST.S        "nNPCACTTraps"                 
  55635   CPTOPSP        -28, 4                         
  55643   ACTION         GetArea                        
  55648   ACTION         GetLocalInt                    
  55653   CPDOWNSP       -8, 4                          
  55661   MOVSP          -4                             
  55667   CPTOPSP        -4, 4                          
  55675   DECSP.I        -8                             
  55681   MOVSP          -4                             
  55687   CPTOPSP        -4, 4                          
  55695   CONST.S        "nNPCACTTraps"                 
  55711   CPTOPSP        -32, 4                         
  55719   ACTION         GetArea                        
  55724   ACTION         SetLocalInt                    
  55729   CONST.F        0                              
  55735   CPTOPSP        -28, 4                         
  55743   ACTION         DestroyObject                  
  55748   CONST.I        0                              
  55754   CONST.S        "That trap is d"..22           
  55780   ACTION         ActionSpeakString              
  55785   JMP            55966                          
  55791   NOP                                           
  55793   CPTOPSP        -4, 4                          
  55801   CPTOPSP        -24, 4                         
  55809   CONST.I        10                             
  55815   SUB.II                                        
  55817   LT.II                                         
  55819   JZ             55901                          
  55825   CONST.I        0                              
  55831   CONST.S        "That wasn\'t ri"..18          
  55853   ACTION         ActionSpeakString              
  55858   CPTOPSP        -24, 4                         
  55866   CONST.S        "sScript"                      
  55877   CPTOPSP        -32, 4                         
  55885   ACTION         GetLocalString                 
  55890   ACTION         ExecuteScript                  
  55895   JMP            55966                          
  55901   NOP                                           
  55903   CONST.I        0                              
  55909   CONST.S        "This trap is t"..48           
  55961   ACTION         ActionSpeakString              
  55966   MOVSP          -4                             
  55972   JMP            55978                          
  55978   MOVSP          -16                            
  55984   JMP            55990                          
  55990   MOVSP          -4                             
  55996   JMP            56002                          
  56002   RET                                           
  56004   CONST.O        0x00000000                     
  56010   CONST.I        9                              
  56016   ACTION         GetHasSkill                    
  56021   CONST.I        1                              
  56027   EQUAL.II                                      
  56029   JZ             56742                          
  56035   RSADD.I                                       
  56037   CONST.I        1                              
  56043   CPDOWNSP       -8, 4                          
  56051   MOVSP          -4                             
  56057   RSADD.O                                       
  56059   RSADD.O                                       
  56061   CONST.F        6                              
  56067   CPTOPSP        -16, 4                         
  56075   CONST.O        0x00000000                     
  56081   CONST.S        "**"                           
  56087   CONST.I        8                              
  56093   JSR            23460                          
  56099   CPDOWNSP       -8, 4                          
  56107   MOVSP          -4                             
  56113   CPTOPSP        -4, 4                          
  56121   CONST.O        0x00000001                     
  56127   NEQUAL.OO                                     
  56129   CPTOPSP        -4, 4                          
  56137   JZ             56161                          
  56143   CPTOPSP        -12, 4                         
  56151   CONST.I        5                              
  56157   LT.II                                         
  56159   LOGAND.II                                     
  56161   CPTOPSP        -4, 4                          
  56169   JZ             56192                          
  56175   CPTOPSP        -8, 4                          
  56183   ACTION         GetLocked                      
  56188   NOT.I                                         
  56190   LOGAND.II                                     
  56192   JZ             56278                          
  56198   CPTOPSP        -8, 4                          
  56206   INCSP.I        -12                            
  56212   MOVSP          -4                             
  56218   RSADD.O                                       
  56220   CONST.F        6                              
  56226   CPTOPSP        -16, 4                         
  56234   CONST.O        0x00000000                     
  56240   CONST.S        "**"                           
  56246   CONST.I        8                              
  56252   JSR            23460                          
  56258   CPDOWNSP       -8, 4                          
  56266   MOVSP          -4                             
  56272   JMP            56113                          
  56278   CPTOPSP        -4, 4                          
  56286   CONST.O        0x00000001                     
  56292   EQUAL.OO                                      
  56294   JZ             56545                          
  56300   CONST.I        1                              
  56306   CPDOWNSP       -12, 4                         
  56314   MOVSP          -4                             
  56320   RSADD.O                                       
  56322   CONST.F        6                              
  56328   CPTOPSP        -16, 4                         
  56336   CONST.O        0x00000000                     
  56342   CONST.S        "**"                           
  56348   CONST.I        8                              
  56354   JSR            23460                          
  56360   CPDOWNSP       -8, 4                          
  56368   MOVSP          -4                             
  56374   CPTOPSP        -4, 4                          
  56382   CONST.O        0x00000001                     
  56388   NEQUAL.OO                                     
  56390   CPTOPSP        -4, 4                          
  56398   JZ             56422                          
  56404   CPTOPSP        -12, 4                         
  56412   CONST.I        5                              
  56418   LT.II                                         
  56420   LOGAND.II                                     
  56422   CPTOPSP        -4, 4                          
  56430   JZ             56453                          
  56436   CPTOPSP        -8, 4                          
  56444   ACTION         GetLocked                      
  56449   NOT.I                                         
  56451   LOGAND.II                                     
  56453   JZ             56539                          
  56459   CPTOPSP        -8, 4                          
  56467   INCSP.I        -12                            
  56473   MOVSP          -4                             
  56479   RSADD.O                                       
  56481   CONST.F        6                              
  56487   CPTOPSP        -16, 4                         
  56495   CONST.O        0x00000000                     
  56501   CONST.S        "**"                           
  56507   CONST.I        8                              
  56513   JSR            23460                          
  56519   CPDOWNSP       -8, 4                          
  56527   MOVSP          -4                             
  56533   JMP            56374                          
  56539   JMP            56545                          
  56545   CPTOPSP        -4, 4                          
  56553   CONST.O        0x00000001                     
  56559   NEQUAL.OO                                     
  56561   CPTOPSP        -4, 4                          
  56569   JZ             56590                          
  56575   CPTOPSP        -8, 4                          
  56583   ACTION         GetLocked                      
  56588   LOGAND.II                                     
  56590   JZ             56730                          
  56596   CONST.F        1                              
  56602   CONST.I        0                              
  56608   CPTOPSP        -12, 4                         
  56616   ACTION         ActionMoveToObject             
  56621   CONST.O        0x00000001                     
  56627   CONST.I        0                              
  56633   CPTOPSP        -12, 4                         
  56641   CONST.I        9                              
  56647   ACTION         ActionUseSkill                 
  56652   STORESTATE.E0  60, 8                          
  56662   JMP            56713                          
  56668   STORESTATE.E0  60, 8                          
  56678   JMP            56700                          
  56684   CPTOPSP        -4, 4                          
  56692   JSR            56744                          
  56698   RET                                           
  56700   CONST.O        0x00000000                     
  56706   ACTION         AssignCommand                  
  56711   RET                                           
  56713   CONST.F        5                              
  56719   ACTION         DelayCommand                   
  56724   JMP            56730                          
  56730   MOVSP          -8                             
  56736   JMP            56742                          
  56742   RET                                           
  56744   CPTOPSP        -4, 4                          
  56752   ACTION         GetLocked                      
  56757   NOT.I                                         
  56759   JZ             56824                          
  56765   STORESTATE.E0  60, 4                          
  56775   JMP            56805                          
  56781   CONST.I        0                              
  56787   CONST.S        "*click*"                      
  56798   ACTION         ActionSpeakString              
  56803   RET                                           
  56805   CPTOPSP        -4, 4                          
  56813   ACTION         AssignCommand                  
  56818   JMP            56824                          
  56824   MOVSP          -4                             
  56830   RET                                           
  56832   CONST.O        0x00000000                     
  56838   CONST.I        93                             
  56844   ACTION         GetHasSpell                    
  56849   CONST.I        0                              
  56855   NEQUAL.II                                     
  56857   JZ             57638                          
  56863   RSADD.I                                       
  56865   CONST.I        1                              
  56871   CPDOWNSP       -8, 4                          
  56879   MOVSP          -4                             
  56885   RSADD.O                                       
  56887   RSADD.O                                       
  56889   CONST.F        10                             
  56895   CPTOPSP        -16, 4                         
  56903   CONST.O        0x00000000                     
  56909   CONST.S        "**"                           
  56915   CONST.I        8                              
  56921   JSR            23460                          
  56927   CPDOWNSP       -8, 4                          
  56935   MOVSP          -4                             
  56941   CPTOPSP        -4, 4                          
  56949   CONST.O        0x00000001                     
  56955   NEQUAL.OO                                     
  56957   CPTOPSP        -4, 4                          
  56965   JZ             56989                          
  56971   CPTOPSP        -12, 4                         
  56979   CONST.I        5                              
  56985   LT.II                                         
  56987   LOGAND.II                                     
  56989   CPTOPSP        -4, 4                          
  56997   JZ             57020                          
  57003   CPTOPSP        -8, 4                          
  57011   ACTION         GetLocked                      
  57016   NOT.I                                         
  57018   LOGAND.II                                     
  57020   JZ             57106                          
  57026   CPTOPSP        -8, 4                          
  57034   INCSP.I        -12                            
  57040   MOVSP          -4                             
  57046   RSADD.O                                       
  57048   CONST.F        10                             
  57054   CPTOPSP        -16, 4                         
  57062   CONST.O        0x00000000                     
  57068   CONST.S        "**"                           
  57074   CONST.I        8                              
  57080   JSR            23460                          
  57086   CPDOWNSP       -8, 4                          
  57094   MOVSP          -4                             
  57100   JMP            56941                          
  57106   CPTOPSP        -4, 4                          
  57114   CONST.O        0x00000001                     
  57120   EQUAL.OO                                      
  57122   JZ             57373                          
  57128   CONST.I        1                              
  57134   CPDOWNSP       -12, 4                         
  57142   MOVSP          -4                             
  57148   RSADD.O                                       
  57150   CONST.F        10                             
  57156   CPTOPSP        -16, 4                         
  57164   CONST.O        0x00000000                     
  57170   CONST.S        "**"                           
  57176   CONST.I        8                              
  57182   JSR            23460                          
  57188   CPDOWNSP       -8, 4                          
  57196   MOVSP          -4                             
  57202   CPTOPSP        -4, 4                          
  57210   CONST.O        0x00000001                     
  57216   NEQUAL.OO                                     
  57218   CPTOPSP        -4, 4                          
  57226   JZ             57250                          
  57232   CPTOPSP        -12, 4                         
  57240   CONST.I        5                              
  57246   LT.II                                         
  57248   LOGAND.II                                     
  57250   CPTOPSP        -4, 4                          
  57258   JZ             57281                          
  57264   CPTOPSP        -8, 4                          
  57272   ACTION         GetLocked                      
  57277   NOT.I                                         
  57279   LOGAND.II                                     
  57281   JZ             57367                          
  57287   CPTOPSP        -8, 4                          
  57295   INCSP.I        -12                            
  57301   MOVSP          -4                             
  57307   RSADD.O                                       
  57309   CONST.F        10                             
  57315   CPTOPSP        -16, 4                         
  57323   CONST.O        0x00000000                     
  57329   CONST.S        "**"                           
  57335   CONST.I        8                              
  57341   JSR            23460                          
  57347   CPDOWNSP       -8, 4                          
  57355   MOVSP          -4                             
  57361   JMP            57202                          
  57367   JMP            57373                          
  57373   CPTOPSP        -4, 4                          
  57381   CONST.O        0x00000001                     
  57387   NEQUAL.OO                                     
  57389   CPTOPSP        -4, 4                          
  57397   JZ             57418                          
  57403   CPTOPSP        -8, 4                          
  57411   ACTION         GetLocked                      
  57416   LOGAND.II                                     
  57418   JZ             57626                          
  57424   CONST.F        1                              
  57430   CONST.I        0                              
  57436   CPTOPSP        -12, 4                         
  57444   ACTION         ActionMoveToObject             
  57449   CONST.I        0                              
  57455   CONST.I        0                              
  57461   CONST.I        0                              
  57467   CONST.I        1                              
  57473   CONST.I        255                            
  57479   CPTOPSP        -24, 4                         
  57487   CONST.I        93                             
  57493   ACTION         ActionCastSpellAtObject        
  57498   STORESTATE.E0  60, 8                          
  57508   JMP            57535                          
  57514   CONST.I        0                              
  57520   CPTOPSP        -8, 4                          
  57528   ACTION         SetLocked                      
  57533   RET                                           
  57535   CPTOPSP        -4, 4                          
  57543   ACTION         AssignCommand                  
  57548   STORESTATE.E0  60, 8                          
  57558   JMP            57609                          
  57564   STORESTATE.E0  60, 8                          
  57574   JMP            57596                          
  57580   CPTOPSP        -4, 4                          
  57588   JSR            56744                          
  57594   RET                                           
  57596   CONST.O        0x00000000                     
  57602   ACTION         AssignCommand                  
  57607   RET                                           
  57609   CONST.F        5                              
  57615   ACTION         DelayCommand                   
  57620   JMP            57626                          
  57626   MOVSP          -8                             
  57632   JMP            57638                          
  57638   RET                                           
  57640   CPTOPSP        -4, 4                          
  57648   CPTOPSP        -4, 4                          
  57656   CONST.I        0                              
  57662   EQUAL.II                                      
  57664   JNZ            57808                          
  57670   CPTOPSP        -4, 4                          
  57678   CONST.I        1                              
  57684   EQUAL.II                                      
  57686   JNZ            58610                          
  57692   CPTOPSP        -4, 4                          
  57700   CONST.I        2                              
  57706   EQUAL.II                                      
  57708   JNZ            59190                          
  57714   CPTOPSP        -4, 4                          
  57722   CONST.I        3                              
  57728   EQUAL.II                                      
  57730   JNZ            59635                          
  57736   CPTOPSP        -4, 4                          
  57744   CONST.I        4                              
  57750   EQUAL.II                                      
  57752   JNZ            60018                          
  57758   CPTOPSP        -4, 4                          
  57766   CONST.I        5                              
  57772   EQUAL.II                                      
  57774   JNZ            60666                          
  57780   CPTOPSP        -4, 4                          
  57788   CONST.I        6                              
  57794   EQUAL.II                                      
  57796   JNZ            61519                          
  57802   JMP            62038                          
  57808   CONST.I        0                              
  57814   CONST.S        "One bright and"..40           
  57858   ACTION         ActionSpeakString              
  57863   CONST.S        "I perchance pa"..40           
  57907   CONST.F        4                              
  57913   JSR            42906                          
  57919   CONST.S        "There I saw my"..41           
  57964   CONST.F        5                              
  57970   JSR            42906                          
  57976   CONST.S        "I happened to "..35           
  58015   CONST.F        5                              
  58021   JSR            42906                          
  58027   CONST.S        "Sing with me: "..41           
  58072   CONST.F        6                              
  58078   JSR            42906                          
  58084   CONST.S        "Don\'t you know"..31          
  58119   CONST.F        4                              
  58125   JSR            42906                          
  58131   CONST.S        "My lass has a "..27           
  58162   CONST.F        4                              
  58168   JSR            42906                          
  58174   CONST.S        "It works and d"..28           
  58206   CONST.F        4                              
  58212   JSR            42906                          
  58218   CONST.S        "So next time y"..32           
  58254   CONST.F        5                              
  58260   JSR            42906                          
  58266   CONST.S        "Make sure its "..30           
  58300   CONST.F        5                              
  58306   JSR            42906                          
  58312   CONST.S        "For prideful t"..24           
  58340   CONST.F        5                              
  58346   JSR            42906                          
  58352   CONST.S        "But, to work t"..36           
  58392   CONST.F        5                              
  58398   JSR            42906                          
  58404   CONST.S        "My lass has a "..27           
  58435   CONST.F        6                              
  58441   JSR            42906                          
  58447   CONST.S        "Don\'t you know"..31          
  58482   CONST.F        4                              
  58488   JSR            42906                          
  58494   CONST.S        "My lass has a "..27           
  58525   CONST.F        4                              
  58531   JSR            42906                          
  58537   CONST.S        "It works and d"..28           
  58569   CONST.F        4                              
  58575   JSR            42906                          
  58581   CONST.F        2                              
  58587   CONST.F        1                              
  58593   CONST.I        105                            
  58599   ACTION         ActionPlayAnimation            
  58604   JMP            62044                          
  58610   CONST.I        0                              
  58616   CONST.S        "Raise your cup"..44           
  58664   ACTION         ActionSpeakString              
  58669   CONST.S        "Stomp your fee"..34           
  58707   CONST.F        5                              
  58713   JSR            42906                          
  58719   CONST.S        "Greet your chu"..29           
  58752   CONST.F        5                              
  58758   JSR            42906                          
  58764   CONST.S        "Show them what"..35           
  58803   CONST.F        5                              
  58809   JSR            42906                          
  58815   CONST.S        "DRINK THEM UND"..26           
  58845   CONST.F        5                              
  58851   JSR            42906                          
  58857   CONST.S        "SLAM THAT ALE "..27           
  58888   CONST.F        4                              
  58894   JSR            42906                          
  58900   CONST.S        "DRINK THEM UND"..26           
  58930   CONST.F        4                              
  58936   JSR            42906                          
  58942   CONST.S        "WATCH THEIR PR"..30           
  58976   CONST.F        4                              
  58982   JSR            42906                          
  58988   CONST.S        "DRINK THEM UND"..26           
  59018   CONST.F        5                              
  59024   JSR            42906                          
  59030   CONST.S        "SLAM THAT ALE "..27           
  59061   CONST.F        4                              
  59067   JSR            42906                          
  59073   CONST.S        "DRINK THEM UND"..26           
  59103   CONST.F        4                              
  59109   JSR            42906                          
  59115   CONST.S        "WATCH THEIR PR"..30           
  59149   CONST.F        4                              
  59155   JSR            42906                          
  59161   CONST.F        2                              
  59167   CONST.F        1                              
  59173   CONST.I        105                            
  59179   ACTION         ActionPlayAnimation            
  59184   JMP            62044                          
  59190   CONST.I        0                              
  59196   CONST.S        "The sea is my "..23           
  59223   ACTION         ActionSpeakString              
  59228   CONST.S        "It is where th"..26           
  59258   CONST.F        5                              
  59264   JSR            42906                          
  59270   CONST.S        "The sea provid"..30           
  59304   CONST.F        5                              
  59310   JSR            42906                          
  59316   CONST.S        "As you all sur"..23           
  59343   CONST.F        5                              
  59349   JSR            42906                          
  59355   CONST.S        "The sea provid"..27           
  59386   CONST.F        5                              
  59392   JSR            42906                          
  59398   CONST.S        "to the wise ma"..31           
  59433   CONST.F        5                              
  59439   JSR            42906                          
  59445   CONST.S        "The sea is as "..23           
  59472   CONST.F        5                              
  59478   JSR            42906                          
  59484   CONST.S        "as the time ho"..25           
  59513   CONST.F        5                              
  59519   JSR            42906                          
  59525   CONST.S        "The sea is my "..24           
  59553   CONST.F        5                              
  59559   JSR            42906                          
  59565   CONST.S        "Whereever the "..25           
  59594   CONST.F        5                              
  59600   JSR            42906                          
  59606   CONST.F        2                              
  59612   CONST.F        1                              
  59618   CONST.I        105                            
  59624   ACTION         ActionPlayAnimation            
  59629   JMP            62044                          
  59635   CONST.I        0                              
  59641   CONST.S        "[SINGING] Why "..51           
  59696   ACTION         ActionSpeakString              
  59701   CONST.S        "Why are your e"..45           
  59750   CONST.F        8                              
  59756   JSR            42906                          
  59762   CONST.S        "Where did you "..49           
  59815   CONST.F        8                              
  59821   JSR            42906                          
  59827   CONST.S        "Find my hand a"..40           
  59871   CONST.F        8                              
  59877   JSR            42906                          
  59883   CONST.S        "If I love you,"..35           
  59922   CONST.F        8                              
  59928   JSR            42906                          
  59934   CONST.S        "Will you be th"..39           
  59977   CONST.F        8                              
  59983   JSR            42906                          
  59989   CONST.F        2                              
  59995   CONST.F        1                              
  60001   CONST.I        105                            
  60007   ACTION         ActionPlayAnimation            
  60012   JMP            62044                          
  60018   CONST.I        0                              
  60024   CONST.S        "[SINGING] See "..39           
  60067   ACTION         ActionSpeakString              
  60072   CONST.S        "That\'s what ma"..34          
  60110   CONST.F        4                              
  60116   JSR            42906                          
  60122   CONST.S        "Hear them scre"..33           
  60159   CONST.F        4                              
  60165   JSR            42906                          
  60171   CONST.S        "That\'s what he"..34          
  60209   CONST.F        4                              
  60215   JSR            42906                          
  60221   CONST.S        "Rape and Pilla"..16           
  60241   CONST.F        4                              
  60247   JSR            42906                          
  60253   CONST.S        "Burn the villa"..16           
  60273   CONST.F        3                              
  60279   JSR            42906                          
  60285   CONST.S        "Rape and Pilla"..16           
  60305   CONST.F        3                              
  60311   JSR            42906                          
  60317   CONST.S        "Rape and Pilla"..16           
  60337   CONST.F        3                              
  60343   JSR            42906                          
  60349   CONST.S        "We don\'t need "..21          
  60374   CONST.F        5                              
  60380   JSR            42906                          
  60386   CONST.S        "We just need s"..22           
  60412   CONST.F        4                              
  60418   JSR            42906                          
  60424   CONST.S        "We don\'t need "..21          
  60449   CONST.F        4                              
  60455   JSR            42906                          
  60461   CONST.S        "We prefer bone"..30           
  60495   CONST.F        4                              
  60501   JSR            42906                          
  60507   CONST.S        "Rape and Pilla"..16           
  60527   CONST.F        4                              
  60533   JSR            42906                          
  60539   CONST.S        "Burn the villa"..16           
  60559   CONST.F        3                              
  60565   JSR            42906                          
  60571   CONST.S        "Rape and pilla"..16           
  60591   CONST.F        3                              
  60597   JSR            42906                          
  60603   CONST.S        "RAPE AND PILLA"..18           
  60625   CONST.F        3                              
  60631   JSR            42906                          
  60637   CONST.F        2                              
  60643   CONST.F        1                              
  60649   CONST.I        105                            
  60655   ACTION         ActionPlayAnimation            
  60660   JMP            62044                          
  60666   CONST.I        0                              
  60672   CONST.S        "[SINGING] T\'wa"..50          
  60726   ACTION         ActionSpeakString              
  60731   CONST.S        "of those the m"..31           
  60766   CONST.F        4                              
  60772   JSR            42906                          
  60778   CONST.S        "T\'wards the ca"..38          
  60820   CONST.F        4                              
  60826   JSR            42906                          
  60832   CONST.S        "Never seen or "..26           
  60862   CONST.F        4                              
  60868   JSR            42906                          
  60874   CONST.S        "The fear was g"..28           
  60906   CONST.F        4                              
  60912   JSR            42906                          
  60918   CONST.S        "The pride had "..24           
  60946   CONST.F        4                              
  60952   JSR            42906                          
  60958   CONST.S        "Then came the "..19           
  60981   CONST.F        4                              
  60987   JSR            42906                          
  60993   CONST.S        "The one that w"..25           
  61022   CONST.F        4                              
  61028   JSR            42906                          
  61034   CONST.S        "T\'wards the mo"..33          
  61071   CONST.F        4                              
  61077   JSR            42906                          
  61083   CONST.S        "N\'er turning t"..26          
  61113   CONST.F        4                              
  61119   JSR            42906                          
  61125   CONST.S        "T\'wards the ca"..31          
  61160   CONST.F        4                              
  61166   JSR            42906                          
  61172   CONST.S        "N\'er consideri"..31          
  61207   CONST.F        4                              
  61213   JSR            42906                          
  61219   CONST.S        "And there he d"..23           
  61246   CONST.F        4                              
  61252   JSR            42906                          
  61258   CONST.S        "And there he d"..21           
  61283   CONST.F        4                              
  61289   JSR            42906                          
  61295   CONST.S        "Lo\' a woman di"..22          
  61321   CONST.F        4                              
  61327   JSR            42906                          
  61333   CONST.S        "Hail! she esca"..24           
  61361   CONST.F        4                              
  61367   JSR            42906                          
  61373   CONST.S        "Hark! it did e"..17           
  61394   CONST.F        4                              
  61400   JSR            42906                          
  61406   CONST.S        "The fear was n"..20           
  61430   CONST.F        4                              
  61436   JSR            42906                          
  61442   CONST.S        "Heads lifted i"..32           
  61478   CONST.F        4                              
  61484   JSR            42906                          
  61490   CONST.F        2                              
  61496   CONST.F        1                              
  61502   CONST.I        105                            
  61508   ACTION         ActionPlayAnimation            
  61513   JMP            62044                          
  61519   CONST.I        0                              
  61525   CONST.S        "[SINGING] Find"..25           
  61554   ACTION         ActionSpeakString              
  61559   CONST.S        "Bolt and Arrow"               
  61577   CONST.F        3                              
  61583   JSR            42906                          
  61589   CONST.S        "Grow the crops"               
  61607   CONST.F        3                              
  61613   JSR            42906                          
  61619   CONST.S        "Tend your shop"               
  61638   CONST.F        3                              
  61644   JSR            42906                          
  61650   CONST.S        "Sail the ships"               
  61668   CONST.F        3                              
  61674   JSR            42906                          
  61680   CONST.S        "Sway your hips"               
  61698   CONST.F        3                              
  61704   JSR            42906                          
  61710   CONST.S        "Kiss the Lass"                
  61727   CONST.F        3                              
  61733   JSR            42906                          
  61739   CONST.S        "Swat her arse"                
  61756   CONST.F        3                              
  61762   JSR            42906                          
  61768   CONST.S        "Grab a Potion"                
  61785   CONST.F        3                              
  61791   JSR            42906                          
  61797   CONST.S        "Forbidden Loti"..16           
  61817   CONST.F        3                              
  61823   JSR            42906                          
  61829   CONST.S        "Swim the River"               
  61847   CONST.F        3                              
  61853   JSR            42906                          
  61859   CONST.S        "Love your give"               
  61878   CONST.F        3                              
  61884   JSR            42906                          
  61890   CONST.S        "Taste the ale"                
  61907   CONST.F        3                              
  61913   JSR            42906                          
  61919   CONST.S        "Drain it well"                
  61936   CONST.F        3                              
  61942   JSR            42906                          
  61948   CONST.S        "Close the bin"                
  61965   CONST.F        3                              
  61971   JSR            42906                          
  61977   CONST.S        "Let\'s sing aga"..16          
  61997   CONST.F        3                              
  62003   JSR            42906                          
  62009   CONST.F        2                              
  62015   CONST.F        1                              
  62021   CONST.I        105                            
  62027   ACTION         ActionPlayAnimation            
  62032   JMP            62044                          
  62038   JMP            62044                          
  62044   MOVSP          -4                             
  62050   MOVSP          -4                             
  62056   RET                                           
  62058   RSADD.I                                       
  62060   CONST.I        0                              
  62066   CPDOWNSP       -8, 4                          
  62074   MOVSP          -4                             
  62080   RSADD.I                                       
  62082   CONST.I        1                              
  62088   CPDOWNSP       -8, 4                          
  62096   MOVSP          -4                             
  62102   RSADD.O                                       
  62104   CPTOPSP        -12, 4                         
  62112   NOT.I                                         
  62114   JZ             62434                          
  62120   RSADD.O                                       
  62122   CONST.F        10                             
  62128   CPTOPSP        -16, 4                         
  62136   CONST.O        0x00000000                     
  62142   CONST.S        "**"                           
  62148   CONST.I        1                              
  62154   JSR            23460                          
  62160   CPDOWNSP       -8, 4                          
  62168   MOVSP          -4                             
  62174   CONST.S        "Wakeupcheck:"                 
  62190   CONST.I        0                              
  62196   CPTOPSP        -12, 4                         
  62204   ACTION         GetName                        
  62209   ADD.SS                                        
  62211   JSR            21544                          
  62217   CPTOPSP        -4, 4                          
  62225   CONST.O        0x00000001                     
  62231   NEQUAL.OO                                     
  62233   JZ             62314                          
  62239   CONST.S        "nGNBSleeping"                 
  62255   CPTOPSP        -8, 4                          
  62263   ACTION         GetLocalInt                    
  62268   CONST.I        1                              
  62274   EQUAL.II                                      
  62276   JZ             62308                          
  62282   CONST.I        1                              
  62288   CPDOWNSP       -16, 4                         
  62296   MOVSP          -4                             
  62302   JMP            62308                          
  62308   JMP            62314                          
  62314   CPTOPSP        -8, 4                          
  62322   INCSP.I        -12                            
  62328   MOVSP          -4                             
  62334   CPTOPSP        -8, 4                          
  62342   CONST.I        5                              
  62348   GT.II                                         
  62350   CPTOPSP        -4, 4                          
  62358   JZ             62378                          
  62364   CPTOPSP        -4, 4                          
  62372   JMP            62394                          
  62378   CPTOPSP        -8, 4                          
  62386   CONST.O        0x00000001                     
  62392   EQUAL.OO                                      
  62394   LOGOR.II                                      
  62396   JZ             62428                          
  62402   CONST.I        1                              
  62408   CPDOWNSP       -16, 4                         
  62416   MOVSP          -4                             
  62422   JMP            62428                          
  62428   JMP            62104                          
  62434   CPTOPSP        -4, 4                          
  62442   CONST.O        0x00000001                     
  62448   NEQUAL.OO                                     
  62450   JZ             62694                          
  62456   CONST.F        0.5                            
  62462   CONST.I        0                              
  62468   CPTOPSP        -12, 4                         
  62476   ACTION         ActionMoveToObject             
  62481   CONST.F        3                              
  62487   CONST.F        1                              
  62493   CONST.I        12                             
  62499   ACTION         ActionPlayAnimation            
  62504   CONST.I        0                              
  62510   CONST.S        "Awaken you."                  
  62525   ACTION         ActionSpeakString              
  62530   STORESTATE.E0  60, 12                         
  62540   JMP            62559                          
  62546   CONST.I        0                              
  62552   ACTION         ClearAllActions                
  62557   RET                                           
  62559   CPTOPSP        -4, 4                          
  62567   ACTION         AssignCommand                  
  62572   STORESTATE.E0  60, 12                         
  62582   JMP            62610                          
  62588   CPTOPSP        -4, 4                          
  62596   CONST.I        30                             
  62602   JSR            62702                          
  62608   RET                                           
  62610   CONST.F        2                              
  62616   ACTION         DelayCommand                   
  62621   CONST.I        0                              
  62627   CONST.S        "nGNBMaxHB"                    
  62640   CPTOPSP        -12, 4                         
  62648   ACTION         SetLocalInt                    
  62653   CONST.I        0                              
  62659   CONST.S        "nGNBSleeping"                 
  62675   CPTOPSP        -12, 4                         
  62683   ACTION         SetLocalInt                    
  62688   JMP            62694                          
  62694   MOVSP          -12                            
  62700   RET                                           
  62702   RSADD.E0                                      
  62704   CPTOPSP        -12, 4                         
  62712   ACTION         GetFirstEffect                 
  62717   CPDOWNSP       -8, 4                          
  62725   MOVSP          -4                             
  62731   CPTOPSP        -4, 4                          
  62739   ACTION         GetIsEffectValid               
  62744   JZ             62870                          
  62750   CPTOPSP        -4, 4                          
  62758   ACTION         GetEffectType                  
  62763   CPTOPSP        -12, 4                         
  62771   EQUAL.II                                      
  62773   JZ             62837                          
  62779   STORESTATE.E0  60, 12                         
  62789   JMP            62818                          
  62795   CPTOPSP        -4, 4                          
  62803   CPTOPSP        -16, 4                         
  62811   ACTION         RemoveEffect                   
  62816   RET                                           
  62818   CPTOPSP        -12, 4                         
  62826   ACTION         AssignCommand                  
  62831   JMP            62837                          
  62837   CPTOPSP        -12, 4                         
  62845   ACTION         GetNextEffect                  
  62850   CPDOWNSP       -8, 4                          
  62858   MOVSP          -4                             
  62864   JMP            62731                          
  62870   MOVSP          -4                             
  62876   MOVSP          -8                             
  62882   RET                                           
  62884   RSADD.O                                       
  62886   RSADD.O                                       
  62888   CONST.F        2                              
  62894   CONST.I        1                              
  62900   CONST.O        0x00000000                     
  62906   CONST.S        "(Campfire)"                   
  62920   CONST.I        64                             
  62926   JSR            23460                          
  62932   CPDOWNSP       -8, 4                          
  62940   MOVSP          -4                             
  62946   CPTOPSP        -4, 4                          
  62954   CONST.O        0x00000001                     
  62960   EQUAL.OO                                      
  62962   JZ             63089                          
  62968   RSADD.E2                                      
  62970   CONST.O        0x00000000                     
  62976   ACTION         GetLocation                    
  62981   CPDOWNSP       -8, 4                          
  62989   MOVSP          -4                             
  62995   CONST.F        0.8                            
  63001   CONST.I        0                              
  63007   CPTOPSP        -12, 4                         
  63015   ACTION         ActionMoveAwayFromLocation     
  63020   CONST.S        ""                             
  63024   CONST.I        1                              
  63030   CPTOPSP        -12, 4                         
  63038   CONST.S        "plc_campfr"                   
  63052   CONST.I        64                             
  63058   ACTION         CreateObject                   
  63063   CPDOWNSP       -12, 4                         
  63071   MOVSP          -4                             
  63077   MOVSP          -4                             
  63083   JMP            63089                          
  63089   MOVSP          -4                             
  63095   RET                                           
  63097   RSADD.I                                       
  63099   CONST.I        1                              
  63105   CPDOWNSP       -8, 4                          
  63113   MOVSP          -4                             
  63119   RSADD.I                                       
  63121   CONST.I        0                              
  63127   CPDOWNSP       -8, 4                          
  63135   MOVSP          -4                             
  63141   RSADD.F                                       
  63143   RSADD.O                                       
  63145   CPTOPSP        -16, 4                         
  63153   CONST.O        0x00000000                     
  63159   CONST.I        1                              
  63165   ACTION         GetNearestObject               
  63170   CPDOWNSP       -8, 4                          
  63178   MOVSP          -4                             
  63184   CPTOPSP        -16, 4                         
  63192   CONST.I        10                             
  63198   LT.II                                         
  63200   CPTOPSP        -4, 4                          
  63208   JZ             63232                          
  63214   CPTOPSP        -8, 4                          
  63222   CONST.O        0x00000001                     
  63228   NEQUAL.OO                                     
  63230   LOGAND.II                                     
  63232   JZ             63482                          
  63238   CONST.O        0x00000000                     
  63244   CPTOPSP        -8, 4                          
  63252   ACTION         GetFactionAverageReputation    
  63257   CPDOWNSP       -16, 4                         
  63265   MOVSP          -4                             
  63271   CONST.O        0x00000000                     
  63277   CPTOPSP        -8, 4                          
  63285   ACTION         GetDistanceBetween             
  63290   CPDOWNSP       -12, 4                         
  63298   MOVSP          -4                             
  63304   CPTOPSP        -8, 4                          
  63312   CONST.F        15                             
  63318   LT.FF                                         
  63320   CPTOPSP        -4, 4                          
  63328   JZ             63352                          
  63334   CPTOPSP        -12, 4                         
  63342   CONST.F        0                              
  63348   NEQUAL.FF                                     
  63350   LOGAND.II                                     
  63352   JZ             63417                          
  63358   CPTOPSP        -12, 4                         
  63366   CONST.I        40                             
  63372   LT.II                                         
  63374   JZ             63411                          
  63380   CONST.F        40                             
  63386   CONST.I        1                              
  63392   CPTOPSP        -12, 4                         
  63400   ACTION         ActionMoveAwayFromObject       
  63405   JMP            63411                          
  63411   JMP            63417                          
  63417   CPTOPSP        -16, 4                         
  63425   INCSP.I        -20                            
  63431   MOVSP          -4                             
  63437   CPTOPSP        -16, 4                         
  63445   CONST.O        0x00000000                     
  63451   CONST.I        1                              
  63457   ACTION         GetNearestObject               
  63462   CPDOWNSP       -8, 4                          
  63470   MOVSP          -4                             
  63476   JMP            63184                          
  63482   MOVSP          -16                            
  63488   RET                                           
  63490   RSADD.S                                       
  63492   CPTOPSP        -8, 4                          
  63500   CPDOWNSP       -8, 4                          
  63508   MOVSP          -4                             
  63514   CONST.I        3                              
  63520   CPTOPSP        -8, 4                          
  63528   ACTION         GetStringLeft                  
  63533   CONST.S        "RWL"                          
  63540   EQUAL.SS                                      
  63542   JZ             63602                          
  63548   CPTOPSP        -4, 4                          
  63556   ACTION         GetStringLength                
  63561   CONST.I        3                              
  63567   SUB.II                                        
  63569   CPTOPSP        -8, 4                          
  63577   ACTION         GetStringRight                 
  63582   CPDOWNSP       -8, 4                          
  63590   MOVSP          -4                             
  63596   JMP            63691                          
  63602   NOP                                           
  63604   CONST.I        2                              
  63610   CPTOPSP        -8, 4                          
  63618   ACTION         GetStringLeft                  
  63623   CONST.S        "RW"                           
  63629   EQUAL.SS                                      
  63631   JZ             63691                          
  63637   CPTOPSP        -4, 4                          
  63645   ACTION         GetStringLength                
  63650   CONST.I        2                              
  63656   SUB.II                                        
  63658   CPTOPSP        -8, 4                          
  63666   ACTION         GetStringRight                 
  63671   CPDOWNSP       -8, 4                          
  63679   MOVSP          -4                             
  63685   JMP            63691                          
  63691   RSADD.O                                       
  63693   CPTOPSP        -8, 4                          
  63701   ACTION         GetWaypointByTag               
  63706   CPDOWNSP       -8, 4                          
  63714   MOVSP          -4                             
  63720   RSADD.I                                       
  63722   RSADD.S                                       
  63724   RSADD.S                                       
  63726   RSADD.I                                       
  63728   CPTOPSP        -20, 4                         
  63736   CONST.O        0x00000001                     
  63742   NEQUAL.OO                                     
  63744   JZ             64541                          
  63750   CONST.I        0                              
  63756   CPTOPSP        -24, 4                         
  63764   ACTION         GetName                        
  63769   CPDOWNSP       -16, 4                         
  63777   MOVSP          -4                             
  63783   CONST.I        0                              
  63789   CPDOWNSP       -20, 4                         
  63797   MOVSP          -4                             
  63803   CPTOPSP        -12, 4                         
  63811   ACTION         GetStringLength                
  63816   CONST.I        0                              
  63822   GT.II                                         
  63824   CPTOPSP        -4, 4                          
  63832   JZ             63856                          
  63838   CPTOPSP        -20, 4                         
  63846   CONST.I        20                             
  63852   LT.II                                         
  63854   LOGAND.II                                     
  63856   JZ             64042                          
  63862   CPTOPSP        -16, 4                         
  63870   INCSP.I        -20                            
  63876   MOVSP          -4                             
  63882   RSADD.S                                       
  63884   CPTOPSP        -16, 4                         
  63892   JSR            22793                          
  63898   CPDOWNSP       -12, 4                         
  63906   MOVSP          -4                             
  63912   RSADD.S                                       
  63914   CPTOPSP        -12, 4                         
  63922   CPTOPSP        -20, 4                         
  63930   JSR            20668                          
  63936   CPDOWNSP       -16, 4                         
  63944   MOVSP          -4                             
  63950   CONST.I        1                              
  63956   CPTOPSP        -16, 4                         
  63964   ACTION         GetStringLeft                  
  63969   CONST.S        "/"                            
  63974   EQUAL.SS                                      
  63976   JZ             64036                          
  63982   CPTOPSP        -12, 4                         
  63990   ACTION         GetStringLength                
  63995   CONST.I        1                              
  64001   SUB.II                                        
  64003   CPTOPSP        -16, 4                         
  64011   ACTION         GetStringRight                 
  64016   CPDOWNSP       -16, 4                         
  64024   MOVSP          -4                             
  64030   JMP            64036                          
  64036   JMP            63803                          
  64042   CPTOPSP        -16, 4                         
  64050   CONST.I        0                              
  64056   GT.II                                         
  64058   JZ             64469                          
  64064   CPTOPSP        -16, 4                         
  64072   ACTION         Random                         
  64077   CONST.I        1                              
  64083   ADD.II                                        
  64085   CPDOWNSP       -8, 4                          
  64093   MOVSP          -4                             
  64099   CONST.I        0                              
  64105   CPTOPSP        -24, 4                         
  64113   ACTION         GetName                        
  64118   CPDOWNSP       -16, 4                         
  64126   MOVSP          -4                             
  64132   CPTOPSP        -16, 4                         
  64140   CONST.I        1                              
  64146   ADD.II                                        
  64148   CONST.S        "nGNBMaxHB"                    
  64161   CONST.O        0x00000000                     
  64167   ACTION         SetLocalInt                    
  64172   CONST.I        0                              
  64178   CPDOWNSP       -20, 4                         
  64186   MOVSP          -4                             
  64192   CPTOPSP        -12, 4                         
  64200   ACTION         GetStringLength                
  64205   CONST.I        0                              
  64211   GT.II                                         
  64213   CPTOPSP        -4, 4                          
  64221   JZ             64247                          
  64227   CPTOPSP        -20, 4                         
  64235   CPTOPSP        -12, 4                         
  64243   LT.II                                         
  64245   LOGAND.II                                     
  64247   JZ             64433                          
  64253   CPTOPSP        -16, 4                         
  64261   INCSP.I        -20                            
  64267   MOVSP          -4                             
  64273   RSADD.S                                       
  64275   CPTOPSP        -16, 4                         
  64283   JSR            22793                          
  64289   CPDOWNSP       -12, 4                         
  64297   MOVSP          -4                             
  64303   RSADD.S                                       
  64305   CPTOPSP        -12, 4                         
  64313   CPTOPSP        -20, 4                         
  64321   JSR            20668                          
  64327   CPDOWNSP       -16, 4                         
  64335   MOVSP          -4                             
  64341   CONST.I        1                              
  64347   CPTOPSP        -16, 4                         
  64355   ACTION         GetStringLeft                  
  64360   CONST.S        "/"                            
  64365   EQUAL.SS                                      
  64367   JZ             64427                          
  64373   CPTOPSP        -12, 4                         
  64381   ACTION         GetStringLength                
  64386   CONST.I        1                              
  64392   SUB.II                                        
  64394   CPTOPSP        -16, 4                         
  64402   ACTION         GetStringRight                 
  64407   CPDOWNSP       -16, 4                         
  64415   MOVSP          -4                             
  64421   JMP            64427                          
  64427   JMP            64192                          
  64433   CONST.I        0                              
  64439   CPTOPSP        -12, 4                         
  64447   ACTION         ActionSpeakString              
  64452   CONST.F        1.5                            
  64458   ACTION         ActionWait                     
  64463   JMP            64535                          
  64469   NOP                                           
  64471   CONST.I        0                              
  64477   CONST.S        "There seems to"..49           
  64530   ACTION         ActionSpeakString              
  64535   JMP            64618                          
  64541   NOP                                           
  64543   CONST.I        0                              
  64549   CONST.S        "I can\'t think "..60          
  64613   ACTION         ActionSpeakString              
  64618   MOVSP          -24                            
  64624   MOVSP          -4                             
  64630   RET                                           
  64632   RSADD.S                                       
  64634   CPTOPSP        -8, 4                          
  64642   ACTION         GetStringLength                
  64647   CONST.I        4                              
  64653   SUB.II                                        
  64655   CPTOPSP        -12, 4                         
  64663   ACTION         GetStringRight                 
  64668   CPDOWNSP       -8, 4                          
  64676   MOVSP          -4                             
  64682   RSADD.I                                       
  64684   CPTOPSP        -8, 4                          
  64692   ACTION         StringToInt                    
  64697   CPDOWNSP       -8, 4                          
  64705   MOVSP          -4                             
  64711   CPTOPSP        -4, 4                          
  64719   CONST.S        "nGNBMaxHB"                    
  64732   CONST.O        0x00000000                     
  64738   ACTION         SetLocalInt                    
  64743   RSADD.I                                       
  64745   CONST.I        1                              
  64751   CPDOWNSP       -8, 4                          
  64759   MOVSP          -4                             
  64765   RSADD.O                                       
  64767   RSADD.O                                       
  64769   CONST.F        5                              
  64775   CPTOPSP        -16, 4                         
  64783   CONST.O        0x00000000                     
  64789   CONST.S        "(Chair|Couch|S"..70           
  64863   CONST.I        64                             
  64869   JSR            23460                          
  64875   CPDOWNSP       -8, 4                          
  64883   MOVSP          -4                             
  64889   CPTOPSP        -4, 4                          
  64897   CONST.O        0x00000001                     
  64903   NEQUAL.OO                                     
  64905   CPTOPSP        -4, 4                          
  64913   JZ             64942                          
  64919   CPTOPSP        -8, 4                          
  64927   ACTION         GetSittingCreature             
  64932   CONST.O        0x00000001                     
  64938   NEQUAL.OO                                     
  64940   LOGAND.II                                     
  64942   JZ             65096                          
  64948   CPTOPSP        -8, 4                          
  64956   INCSP.I        -12                            
  64962   MOVSP          -4                             
  64968   RSADD.O                                       
  64970   CONST.F        5                              
  64976   CPTOPSP        -16, 4                         
  64984   CONST.O        0x00000000                     
  64990   CONST.S        "(Chair|Couch|S"..70           
  65064   CONST.I        64                             
  65070   JSR            23460                          
  65076   CPDOWNSP       -8, 4                          
  65084   MOVSP          -4                             
  65090   JMP            64889                          
  65096   CPTOPSP        -4, 4                          
  65104   CONST.O        0x00000001                     
  65110   NEQUAL.OO                                     
  65112   JZ             65162                          
  65118   CONST.F        1                              
  65124   CONST.I        0                              
  65130   CPTOPSP        -12, 4                         
  65138   ACTION         ActionMoveToObject             
  65143   CPTOPSP        -4, 4                          
  65151   ACTION         ActionSit                      
  65156   JMP            65162                          
  65162   CONST.I        0                              
  65168   CONST.S        "nGNBDisabled"                 
  65184   CONST.O        0x00000000                     
  65190   ACTION         SetLocalInt                    
  65195   MOVSP          -16                            
  65201   MOVSP          -4                             
  65207   RET                                           
  65209   RSADD.I                                       
  65211   CONST.I        1                              
  65217   CPDOWNSP       -8, 4                          
  65225   MOVSP          -4                             
  65231   RSADD.O                                       
  65233   CPTOPSP        -8, 4                          
  65241   CONST.O        0x00000000                     
  65247   CONST.I        8                              
  65253   ACTION         GetNearestObject               
  65258   CPDOWNSP       -8, 4                          
  65266   MOVSP          -4                             
  65272   CPTOPSP        -4, 4                          
  65280   CONST.O        0x00000001                     
  65286   NEQUAL.OO                                     
  65288   CPTOPSP        -4, 4                          
  65296   JZ             65320                          
  65302   CPTOPSP        -12, 4                         
  65310   CONST.I        10                             
  65316   LT.II                                         
  65318   LOGAND.II                                     
  65320   JZ             65448                          
  65326   CPTOPSP        -4, 4                          
  65334   ACTION         GetLocked                      
  65339   CPTOPSP        -16, 4                         
  65347   NEQUAL.II                                     
  65349   JZ             65381                          
  65355   CONST.I        20                             
  65361   CPDOWNSP       -12, 4                         
  65369   MOVSP          -4                             
  65375   JMP            65442                          
  65381   NOP                                           
  65383   CPTOPSP        -8, 4                          
  65391   INCSP.I        -12                            
  65397   MOVSP          -4                             
  65403   CPTOPSP        -8, 4                          
  65411   CONST.O        0x00000000                     
  65417   CONST.I        8                              
  65423   ACTION         GetNearestObject               
  65428   CPDOWNSP       -8, 4                          
  65436   MOVSP          -4                             
  65442   JMP            65272                          
  65448   CPTOPSP        -4, 4                          
  65456   CONST.O        0x00000001                     
  65462   EQUAL.OO                                      
  65464   JZ             65711                          
  65470   CONST.I        1                              
  65476   CPDOWNSP       -12, 4                         
  65484   MOVSP          -4                             
  65490   CPTOPSP        -8, 4                          
  65498   CONST.O        0x00000000                     
  65504   CONST.I        64                             
  65510   ACTION         GetNearestObject               
  65515   CPDOWNSP       -8, 4                          
  65523   MOVSP          -4                             
  65529   CPTOPSP        -4, 4                          
  65537   CONST.O        0x00000001                     
  65543   NEQUAL.OO                                     
  65545   CPTOPSP        -4, 4                          
  65553   JZ             65577                          
  65559   CPTOPSP        -12, 4                         
  65567   CONST.I        10                             
  65573   LT.II                                         
  65575   LOGAND.II                                     
  65577   JZ             65705                          
  65583   CPTOPSP        -4, 4                          
  65591   ACTION         GetLocked                      
  65596   CPTOPSP        -16, 4                         
  65604   NEQUAL.II                                     
  65606   JZ             65638                          
  65612   CONST.I        20                             
  65618   CPDOWNSP       -12, 4                         
  65626   MOVSP          -4                             
  65632   JMP            65699                          
  65638   NOP                                           
  65640   CPTOPSP        -8, 4                          
  65648   INCSP.I        -12                            
  65654   MOVSP          -4                             
  65660   CPTOPSP        -8, 4                          
  65668   CONST.O        0x00000000                     
  65674   CONST.I        64                             
  65680   ACTION         GetNearestObject               
  65685   CPDOWNSP       -8, 4                          
  65693   MOVSP          -4                             
  65699   JMP            65529                          
  65705   JMP            65711                          
  65711   CPTOPSP        -4, 4                          
  65719   CONST.O        0x00000001                     
  65725   NEQUAL.OO                                     
  65727   JZ             65862                          
  65733   CONST.F        1                              
  65739   CONST.I        0                              
  65745   CPTOPSP        -12, 4                         
  65753   ACTION         ActionMoveToObject             
  65758   CONST.F        3                              
  65764   CONST.F        1                              
  65770   CONST.I        13                             
  65776   ACTION         ActionPlayAnimation            
  65781   STORESTATE.E0  60, 12                         
  65791   JMP            65851                          
  65797   STORESTATE.E0  60, 12                         
  65807   JMP            65836                          
  65813   CPTOPSP        -12, 4                         
  65821   CPTOPSP        -8, 4                          
  65829   ACTION         SetLocked                      
  65834   RET                                           
  65836   CPTOPSP        -4, 4                          
  65844   ACTION         AssignCommand                  
  65849   RET                                           
  65851   ACTION         ActionDoCommand                
  65856   JMP            65862                          
  65862   MOVSP          -8                             
  65868   MOVSP          -4                             
  65874   RET                                           
  65876   CONST.I        1                              
  65882   CONST.O        0x00000000                     
  65888   ACTION         SetListening                   
  65893   CONST.I        112670                         
  65899   CONST.S        "Did you hear**"               
  65917   CONST.O        0x00000000                     
  65923   ACTION         SetListenPattern               
  65928   CONST.S        "Did you hear**"               
  65946   CONST.S        "sGNBListen"                   
  65960   CONST.O        0x00000000                     
  65966   ACTION         SetLocalString                 
  65971   CONST.S        "$Dgennpc_userd"..16           
  65991   JSR            65999                          
  65997   RET                                           
  65999   RSADD.S                                       
  66001   CPTOPSP        -8, 4                          
  66009   CPDOWNSP       -8, 4                          
  66017   MOVSP          -4                             
  66023   CPTOPSP        -4, 4                          
  66031   ACTION         GetStringLength                
  66036   CONST.I        1                              
  66042   SUB.II                                        
  66044   CPTOPSP        -8, 4                          
  66052   ACTION         GetStringRight                 
  66057   CPDOWNSP       -8, 4                          
  66065   MOVSP          -4                             
  66071   RSADD.S                                       
  66073   CONST.I        1                              
  66079   CPTOPSP        -12, 4                         
  66087   ACTION         GetStringLeft                  
  66092   CPDOWNSP       -8, 4                          
  66100   MOVSP          -4                             
  66106   CPTOPSP        -8, 4                          
  66114   ACTION         GetStringLength                
  66119   CONST.I        1                              
  66125   SUB.II                                        
  66127   CPTOPSP        -12, 4                         
  66135   ACTION         GetStringRight                 
  66140   CPDOWNSP       -12, 4                         
  66148   MOVSP          -4                             
  66154   RSADD.S                                       
  66156   CONST.S        "NONE"                         
  66164   CPDOWNSP       -8, 4                          
  66172   MOVSP          -4                             
  66178   CPTOPSP        -8, 4                          
  66186   CONST.S        "1"                            
  66191   EQUAL.SS                                      
  66193   JZ             66235                          
  66199   CONST.S        "sCRSPBlocked"                 
  66215   CPDOWNSP       -8, 4                          
  66223   MOVSP          -4                             
  66229   JMP            67041                          
  66235   NOP                                           
  66237   CPTOPSP        -8, 4                          
  66245   CONST.S        "2"                            
  66250   EQUAL.SS                                      
  66252   JZ             66290                          
  66258   CONST.S        "sCRSPCRE"                     
  66270   CPDOWNSP       -8, 4                          
  66278   MOVSP          -4                             
  66284   JMP            67041                          
  66290   NOP                                           
  66292   CPTOPSP        -8, 4                          
  66300   CONST.S        "3"                            
  66305   EQUAL.SS                                      
  66307   JZ             66354                          
  66313   CONST.S        "sCRSPConversat"..17           
  66334   CPDOWNSP       -8, 4                          
  66342   MOVSP          -4                             
  66348   JMP            67041                          
  66354   NOP                                           
  66356   CPTOPSP        -8, 4                          
  66364   CONST.S        "4"                            
  66369   EQUAL.SS                                      
  66371   JZ             66413                          
  66377   CONST.S        "sCRSPDamaged"                 
  66393   CPDOWNSP       -8, 4                          
  66401   MOVSP          -4                             
  66407   JMP            67041                          
  66413   NOP                                           
  66415   CPTOPSP        -8, 4                          
  66423   CONST.S        "5"                            
  66428   EQUAL.SS                                      
  66430   JZ             66470                          
  66436   CONST.S        "sCRSPDeath"                   
  66450   CPDOWNSP       -8, 4                          
  66458   MOVSP          -4                             
  66464   JMP            67041                          
  66470   NOP                                           
  66472   CPTOPSP        -8, 4                          
  66480   CONST.S        "6"                            
  66485   EQUAL.SS                                      
  66487   JZ             66531                          
  66493   CONST.S        "sCRSPDisturbed"               
  66511   CPDOWNSP       -8, 4                          
  66519   MOVSP          -4                             
  66525   JMP            67041                          
  66531   NOP                                           
  66533   CPTOPSP        -8, 4                          
  66541   CONST.S        "7"                            
  66546   EQUAL.SS                                      
  66548   JZ             66585                          
  66554   CONST.S        "sCRSPHB"                      
  66565   CPDOWNSP       -8, 4                          
  66573   MOVSP          -4                             
  66579   JMP            67041                          
  66585   NOP                                           
  66587   CPTOPSP        -8, 4                          
  66595   CONST.S        "8"                            
  66600   EQUAL.SS                                      
  66602   JZ             66647                          
  66608   CONST.S        "sCRSPPerceptio"               
  66627   CPDOWNSP       -8, 4                          
  66635   MOVSP          -4                             
  66641   JMP            67041                          
  66647   NOP                                           
  66649   CPTOPSP        -8, 4                          
  66657   CONST.S        "9"                            
  66662   EQUAL.SS                                      
  66664   JZ             66701                          
  66670   CONST.S        "sCRSPPA"                      
  66681   CPDOWNSP       -8, 4                          
  66689   MOVSP          -4                             
  66695   JMP            67041                          
  66701   NOP                                           
  66703   CPTOPSP        -8, 4                          
  66711   CONST.S        "A"                            
  66716   EQUAL.SS                                      
  66718   JZ             66759                          
  66724   CONST.S        "sCRSPRested"                  
  66739   CPDOWNSP       -8, 4                          
  66747   MOVSP          -4                             
  66753   JMP            67041                          
  66759   NOP                                           
  66761   CPTOPSP        -8, 4                          
  66769   CONST.S        "B"                            
  66774   EQUAL.SS                                      
  66776   JZ             66816                          
  66782   CONST.S        "sCRSPSpawn"                   
  66796   CPDOWNSP       -8, 4                          
  66804   MOVSP          -4                             
  66810   JMP            67041                          
  66816   NOP                                           
  66818   CPTOPSP        -8, 4                          
  66826   CONST.S        "C"                            
  66831   EQUAL.SS                                      
  66833   JZ             66871                          
  66839   CONST.S        "sCRSPSCA"                     
  66851   CPDOWNSP       -8, 4                          
  66859   MOVSP          -4                             
  66865   JMP            67041                          
  66871   NOP                                           
  66873   CPTOPSP        -8, 4                          
  66881   CONST.S        "D"                            
  66886   EQUAL.SS                                      
  66888   JZ             66927                          
  66894   CONST.S        "sCRSPUser"                    
  66907   CPDOWNSP       -8, 4                          
  66915   MOVSP          -4                             
  66921   JMP            67041                          
  66927   NOP                                           
  66929   CPTOPSP        -8, 4                          
  66937   CONST.S        "E"                            
  66942   EQUAL.SS                                      
  66944   JZ             66984                          
  66950   CONST.S        "sCRSPConvN"                   
  66964   CPDOWNSP       -8, 4                          
  66972   MOVSP          -4                             
  66978   JMP            67041                          
  66984   NOP                                           
  66986   CPTOPSP        -8, 4                          
  66994   CONST.S        "F"                            
  66999   EQUAL.SS                                      
  67001   JZ             67041                          
  67007   CONST.S        "sCRSPConvA"                   
  67021   CPDOWNSP       -8, 4                          
  67029   MOVSP          -4                             
  67035   JMP            67041                          
  67041   CPTOPSP        -4, 4                          
  67049   CONST.S        "NONE"                         
  67057   NEQUAL.SS                                     
  67059   JZ             67187                          
  67065   CONST.S        "SCRIPT SET:"                  
  67080   CONST.I        0                              
  67086   CONST.O        0x00000000                     
  67092   ACTION         GetName                        
  67097   ADD.SS                                        
  67099   CONST.S        " Script Var:"                 
  67115   ADD.SS                                        
  67117   CPTOPSP        -8, 4                          
  67125   ADD.SS                                        
  67127   CONST.S        " Set:"                        
  67136   ADD.SS                                        
  67138   CPTOPSP        -16, 4                         
  67146   ADD.SS                                        
  67148   JSR            21544                          
  67154   CPTOPSP        -12, 4                         
  67162   CPTOPSP        -8, 4                          
  67170   CONST.O        0x00000000                     
  67176   ACTION         SetLocalString                 
  67181   JMP            67187                          
  67187   CPTOPSP        -8, 4                          
  67195   CONST.S        "7"                            
  67200   EQUAL.SS                                      
  67202   JZ             67627                          
  67208   CONST.S        "sGNBActions"                  
  67223   CONST.O        0x00000000                     
  67229   ACTION         DeleteLocalString              
  67234   CONST.S        "nGNBState"                    
  67247   CONST.O        0x00000000                     
  67253   ACTION         DeleteLocalInt                 
  67258   CONST.S        "nGNBMaxHB"                    
  67271   CONST.O        0x00000000                     
  67277   ACTION         DeleteLocalInt                 
  67282   CONST.S        "nGNBHBCount"                  
  67297   CONST.O        0x00000000                     
  67303   ACTION         DeleteLocalInt                 
  67308   CONST.S        "sGNBDTag"                     
  67320   CONST.O        0x00000000                     
  67326   ACTION         DeleteLocalString              
  67331   CONST.S        "nGNBRun"                      
  67342   CONST.O        0x00000000                     
  67348   ACTION         DeleteLocalInt                 
  67353   CONST.S        "fGNBPause"                    
  67366   CONST.O        0x00000000                     
  67372   ACTION         DeleteLocalFloat               
  67377   CONST.S        "sGNBHours"                    
  67390   CONST.O        0x00000000                     
  67396   ACTION         DeleteLocalString              
  67401   CONST.S        "nGNBLagMeth"                  
  67416   CONST.O        0x00000000                     
  67422   ACTION         DeleteLocalInt                 
  67427   CONST.S        "nGNBLagCount"                 
  67443   CONST.O        0x00000000                     
  67449   ACTION         DeleteLocalInt                 
  67454   CONST.S        "nWaitFullHB"                  
  67469   CONST.O        0x00000000                     
  67475   ACTION         DeleteLocalInt                 
  67480   CONST.S        "nASMethod"                    
  67493   CONST.O        0x00000000                     
  67499   ACTION         DeleteLocalInt                 
  67504   CONST.S        "fDist"                        
  67513   CONST.O        0x00000000                     
  67519   ACTION         DeleteLocalFloat               
  67524   CONST.S        "sAct"                         
  67532   CONST.O        0x00000000                     
  67538   ACTION         DeleteLocalString              
  67543   CONST.S        "nGNBCState"                   
  67557   CONST.O        0x00000000                     
  67563   ACTION         DeleteLocalInt                 
  67568   CONST.S        "nNN"                          
  67575   CONST.O        0x00000000                     
  67581   ACTION         DeleteLocalInt                 
  67586   CONST.S        "nGNBLDest"                    
  67599   CONST.O        0x00000000                     
  67605   ACTION         DeleteLocalInt                 
  67610   CONST.I        0                              
  67616   ACTION         ClearAllActions                
  67621   JMP            67627                          
  67627   MOVSP          -12                            
  67633   MOVSP          -4                             
  67639   RET                                           
  67641   RSADD.I                                       
  67643   CONST.I        1                              
  67649   CPDOWNSP       -8, 4                          
  67657   MOVSP          -4                             
  67663   RSADD.I                                       
  67665   CONST.I        0                              
  67671   CPDOWNSP       -8, 4                          
  67679   MOVSP          -4                             
  67685   RSADD.I                                       
  67687   CONST.I        0                              
  67693   CPDOWNSP       -8, 4                          
  67701   MOVSP          -4                             
  67707   RSADD.I                                       
  67709   RSADD.I                                       
  67711   RSADD.O                                       
  67713   CPTOPSP        -24, 4                         
  67721   CONST.O        0x00000000                     
  67727   CONST.I        1                              
  67733   ACTION         GetNearestObject               
  67738   CPDOWNSP       -8, 4                          
  67746   MOVSP          -4                             
  67752   CPTOPSP        -24, 4                         
  67760   CONST.I        10                             
  67766   LT.II                                         
  67768   CPTOPSP        -4, 4                          
  67776   JZ             67800                          
  67782   CPTOPSP        -8, 4                          
  67790   CONST.O        0x00000001                     
  67796   NEQUAL.OO                                     
  67798   LOGAND.II                                     
  67800   JZ             68403                          
  67806   CONST.O        0x00000000                     
  67812   ACTION         GetHitDice                     
  67817   CPDOWNSP       -16, 4                         
  67825   MOVSP          -4                             
  67831   CPTOPSP        -4, 4                          
  67839   ACTION         GetHitDice                     
  67844   CPDOWNSP       -12, 4                         
  67852   MOVSP          -4                             
  67858   CPTOPSP        -12, 4                         
  67866   CPTOPSP        -12, 4                         
  67874   CONST.I        5                              
  67880   SUB.II                                        
  67882   LT.II                                         
  67884   JZ             67936                          
  67890   CONST.I        1                              
  67896   CPDOWNSP       -20, 4                         
  67904   MOVSP          -4                             
  67910   CONST.I        20                             
  67916   CPDOWNSP       -28, 4                         
  67924   MOVSP          -4                             
  67930   JMP            68316                          
  67936   NOP                                           
  67938   CPTOPSP        -4, 4                          
  67946   ACTION         GetMaxHitPoints                
  67951   CPDOWNSP       -16, 4                         
  67959   MOVSP          -4                             
  67965   CPTOPSP        -4, 4                          
  67973   ACTION         GetCurrentHitPoints            
  67978   CPDOWNSP       -12, 4                         
  67986   MOVSP          -4                             
  67992   CPTOPSP        -8, 4                          
  68000   CPTOPSP        -16, 4                         
  68008   CONST.I        2                              
  68014   DIV.II                                        
  68016   LT.II                                         
  68018   JZ             68070                          
  68024   CONST.I        2                              
  68030   CPDOWNSP       -20, 4                         
  68038   MOVSP          -4                             
  68044   CONST.I        20                             
  68050   CPDOWNSP       -28, 4                         
  68058   MOVSP          -4                             
  68064   JMP            68316                          
  68070   NOP                                           
  68072   CPTOPSP        -4, 4                          
  68080   ACTION         GetCreatureSize                
  68085   CPDOWNSP       -16, 4                         
  68093   MOVSP          -4                             
  68099   CPTOPSP        -12, 4                         
  68107   CONST.I        5                              
  68113   EQUAL.II                                      
  68115   CPTOPSP        -4, 4                          
  68123   JZ             68143                          
  68129   CPTOPSP        -4, 4                          
  68137   JMP            68159                          
  68143   CPTOPSP        -16, 4                         
  68151   CONST.I        4                              
  68157   EQUAL.II                                      
  68159   LOGOR.II                                      
  68161   JZ             68213                          
  68167   CONST.I        3                              
  68173   CPDOWNSP       -20, 4                         
  68181   MOVSP          -4                             
  68187   CONST.I        20                             
  68193   CPDOWNSP       -28, 4                         
  68201   MOVSP          -4                             
  68207   JMP            68316                          
  68213   NOP                                           
  68215   CPTOPSP        -4, 4                          
  68223   CONST.O        0x00000000                     
  68229   ACTION         GetFactionAverageReputation    
  68234   CPDOWNSP       -16, 4                         
  68242   MOVSP          -4                             
  68248   CPTOPSP        -12, 4                         
  68256   CONST.I        50                             
  68262   LT.II                                         
  68264   JZ             68316                          
  68270   CONST.I        4                              
  68276   CPDOWNSP       -20, 4                         
  68284   MOVSP          -4                             
  68290   CONST.I        20                             
  68296   CPDOWNSP       -28, 4                         
  68304   MOVSP          -4                             
  68310   JMP            68316                          
  68316   CPTOPSP        -20, 4                         
  68324   NOT.I                                         
  68326   JZ             68397                          
  68332   CPTOPSP        -24, 4                         
  68340   INCSP.I        -28                            
  68346   MOVSP          -4                             
  68352   CPTOPSP        -24, 4                         
  68360   CONST.O        0x00000000                     
  68366   CONST.I        1                              
  68372   ACTION         GetNearestObject               
  68377   CPDOWNSP       -8, 4                          
  68385   MOVSP          -4                             
  68391   JMP            68397                          
  68397   JMP            67752                          
  68403   CPTOPSP        -20, 4                         
  68411   JZ             69941                          
  68417   CONST.I        3                              
  68423   ACTION         Random                         
  68428   CONST.I        1                              
  68434   ADD.II                                        
  68436   CPDOWNSP       -16, 4                         
  68444   MOVSP          -4                             
  68450   RSADD.S                                       
  68452   CONST.S        ""                             
  68456   CPDOWNSP       -8, 4                          
  68464   MOVSP          -4                             
  68470   CPTOPSP        -20, 4                         
  68478   CPTOPSP        -4, 4                          
  68486   CONST.I        1                              
  68492   EQUAL.II                                      
  68494   JNZ            68572                          
  68500   CPTOPSP        -4, 4                          
  68508   CONST.I        2                              
  68514   EQUAL.II                                      
  68516   JNZ            68929                          
  68522   CPTOPSP        -4, 4                          
  68530   CONST.I        3                              
  68536   EQUAL.II                                      
  68538   JNZ            69218                          
  68544   CPTOPSP        -4, 4                          
  68552   CONST.I        4                              
  68558   EQUAL.II                                      
  68560   JNZ            69543                          
  68566   JMP            69917                          
  68572   CPTOPSP        -20, 4                         
  68580   CONST.I        1                              
  68586   EQUAL.II                                      
  68588   JZ             68649                          
  68594   CONST.S        "Wow! That guy "..31           
  68629   CPDOWNSP       -12, 4                         
  68637   MOVSP          -4                             
  68643   JMP            68886                          
  68649   NOP                                           
  68651   CPTOPSP        -20, 4                         
  68659   CONST.I        2                              
  68665   EQUAL.II                                      
  68667   JZ             68761                          
  68673   CONST.S        "Whoa, I wouldn"..64           
  68741   CPDOWNSP       -12, 4                         
  68749   MOVSP          -4                             
  68755   JMP            68886                          
  68761   NOP                                           
  68763   CPTOPSP        -20, 4                         
  68771   CONST.I        3                              
  68777   EQUAL.II                                      
  68779   JZ             68886                          
  68785   CONST.S        "I\'m sorry.  I "..77          
  68866   CPDOWNSP       -12, 4                         
  68874   MOVSP          -4                             
  68880   JMP            68886                          
  68886   CPTOPSP        -12, 4                         
  68894   ACTION         GetFacing                      
  68899   ACTION         SetFacing                      
  68904   CONST.I        0                              
  68910   CPTOPSP        -12, 4                         
  68918   ACTION         ActionSpeakString              
  68923   JMP            69923                          
  68929   CPTOPSP        -20, 4                         
  68937   CONST.I        1                              
  68943   EQUAL.II                                      
  68945   JZ             69001                          
  68951   CONST.S        "Oh gosh, you n"..26           
  68981   CPDOWNSP       -12, 4                         
  68989   MOVSP          -4                             
  68995   JMP            69175                          
  69001   NOP                                           
  69003   CPTOPSP        -20, 4                         
  69011   CONST.I        2                              
  69017   EQUAL.II                                      
  69019   JZ             69073                          
  69025   CONST.S        "Ummm... you\'re"..24          
  69053   CPDOWNSP       -12, 4                         
  69061   MOVSP          -4                             
  69067   JMP            69175                          
  69073   NOP                                           
  69075   CPTOPSP        -20, 4                         
  69083   CONST.I        3                              
  69089   EQUAL.II                                      
  69091   JZ             69175                          
  69097   CONST.S        "You need to se"..54           
  69155   CPDOWNSP       -12, 4                         
  69163   MOVSP          -4                             
  69169   JMP            69175                          
  69175   CPTOPSP        -12, 4                         
  69183   ACTION         GetFacing                      
  69188   ACTION         SetFacing                      
  69193   CONST.I        0                              
  69199   CPTOPSP        -12, 4                         
  69207   ACTION         ActionSpeakString              
  69212   JMP            69923                          
  69218   CPTOPSP        -20, 4                         
  69226   CONST.I        1                              
  69232   EQUAL.II                                      
  69234   JZ             69273                          
  69240   CONST.S        "BIG!!!!!!"                    
  69253   CPDOWNSP       -12, 4                         
  69261   MOVSP          -4                             
  69267   JMP            69446                          
  69273   NOP                                           
  69275   CPTOPSP        -20, 4                         
  69283   CONST.I        2                              
  69289   EQUAL.II                                      
  69291   JZ             69359                          
  69297   CONST.S        "Wow!  I better"..38           
  69339   CPDOWNSP       -12, 4                         
  69347   MOVSP          -4                             
  69353   JMP            69446                          
  69359   NOP                                           
  69361   CPTOPSP        -20, 4                         
  69369   CONST.I        3                              
  69375   EQUAL.II                                      
  69377   JZ             69446                          
  69383   CONST.S        "An earthquake?"..39           
  69426   CPDOWNSP       -12, 4                         
  69434   MOVSP          -4                             
  69440   JMP            69446                          
  69446   CONST.F        2                              
  69452   CONST.F        1                              
  69458   CONST.I        109                            
  69464   ACTION         ActionPlayAnimation            
  69469   CONST.I        0                              
  69475   CPTOPSP        -12, 4                         
  69483   ACTION         ActionSpeakString              
  69488   CONST.F        8                              
  69494   CONST.I        1                              
  69500   CPTOPSP        -20, 4                         
  69508   ACTION         ActionMoveAwayFromObject       
  69513   CONST.I        3                              
  69519   CONST.S        "nGNBMaxHB"                    
  69532   CONST.O        0x00000000                     
  69538   ACTION         SetLocalInt                    
  69543   CPTOPSP        -20, 4                         
  69551   CONST.I        1                              
  69557   EQUAL.II                                      
  69559   JZ             69632                          
  69565   CONST.S        "Ughhh... there"..43           
  69612   CPDOWNSP       -12, 4                         
  69620   MOVSP          -4                             
  69626   JMP            69837                          
  69632   NOP                                           
  69634   CPTOPSP        -20, 4                         
  69642   CONST.I        2                              
  69648   EQUAL.II                                      
  69650   JZ             69720                          
  69656   CONST.S        "They\'ll let an"..40          
  69700   CPDOWNSP       -12, 4                         
  69708   MOVSP          -4                             
  69714   JMP            69837                          
  69720   NOP                                           
  69722   CPTOPSP        -20, 4                         
  69730   CONST.I        3                              
  69736   EQUAL.II                                      
  69738   JZ             69837                          
  69744   CONST.S        "Look what came"..69           
  69817   CPDOWNSP       -12, 4                         
  69825   MOVSP          -4                             
  69831   JMP            69837                          
  69837   CONST.I        0                              
  69843   CPTOPSP        -12, 4                         
  69851   ACTION         ActionSpeakString              
  69856   CONST.F        25                             
  69862   CONST.I        0                              
  69868   CPTOPSP        -20, 4                         
  69876   ACTION         ActionMoveAwayFromObject       
  69881   CONST.I        4                              
  69887   CONST.S        "nGNBMaxHB"                    
  69900   CONST.O        0x00000000                     
  69906   ACTION         SetLocalInt                    
  69911   JMP            69923                          
  69917   JMP            69923                          
  69923   MOVSP          -4                             
  69929   MOVSP          -4                             
  69935   JMP            69941                          
  69941   MOVSP          -24                            
  69947   RET                                           
  69949   RSADD.I                                       
  69951   CONST.I        1                              
  69957   CPDOWNSP       -8, 4                          
  69965   MOVSP          -4                             
  69971   RSADD.I                                       
  69973   CONST.I        0                              
  69979   CPDOWNSP       -8, 4                          
  69987   MOVSP          -4                             
  69993   RSADD.O                                       
  69995   CPTOPSP        -12, 4                         
  70003   CONST.O        0x00000000                     
  70009   CONST.I        8                              
  70015   ACTION         GetNearestObject               
  70020   CPDOWNSP       -8, 4                          
  70028   MOVSP          -4                             
  70034   CPTOPSP        -8, 4                          
  70042   CONST.I        10                             
  70048   LT.II                                         
  70050   CPTOPSP        -4, 4                          
  70058   JZ             70082                          
  70064   CPTOPSP        -8, 4                          
  70072   CONST.O        0x00000001                     
  70078   NEQUAL.OO                                     
  70080   LOGAND.II                                     
  70082   JZ             70173                          
  70088   CPTOPSP        -8, 4                          
  70096   INCSP.I        -12                            
  70102   MOVSP          -4                             
  70108   CPTOPSP        -12, 4                         
  70116   INCSP.I        -16                            
  70122   MOVSP          -4                             
  70128   CPTOPSP        -12, 4                         
  70136   CONST.O        0x00000000                     
  70142   CONST.I        8                              
  70148   ACTION         GetNearestObject               
  70153   CPDOWNSP       -8, 4                          
  70161   MOVSP          -4                             
  70167   JMP            70034                          
  70173   CPTOPSP        -8, 4                          
  70181   ACTION         Random                         
  70186   CONST.I        1                              
  70192   ADD.II                                        
  70194   CPDOWNSP       -16, 4                         
  70202   MOVSP          -4                             
  70208   CPTOPSP        -12, 4                         
  70216   CONST.O        0x00000000                     
  70222   CONST.I        8                              
  70228   ACTION         GetNearestObject               
  70233   CPDOWNSP       -8, 4                          
  70241   MOVSP          -4                             
  70247   CPTOPSP        -4, 4                          
  70255   ACTION         GetTag                         
  70260   CONST.S        "sGNBDTag"                     
  70272   CONST.O        0x00000000                     
  70278   ACTION         SetLocalString                 
  70283   CONST.I        0                              
  70289   CONST.S        "nGNBState"                    
  70302   CONST.O        0x00000000                     
  70308   ACTION         SetLocalInt                    
  70313   MOVSP          -12                            
  70319   RET                                           
  70321   RSADD.S                                       
  70323   CPTOPSP        -8, 4                          
  70331   ACTION         GetStringLength                
  70336   CONST.I        2                              
  70342   SUB.II                                        
  70344   CPTOPSP        -12, 4                         
  70352   ACTION         GetStringRight                 
  70357   CPDOWNSP       -8, 4                          
  70365   MOVSP          -4                             
  70371   RSADD.O                                       
  70373   CONST.I        1                              
  70379   CONST.O        0x00000000                     
  70385   CPTOPSP        -16, 4                         
  70393   ACTION         GetNearestObjectByTag          
  70398   CPDOWNSP       -8, 4                          
  70406   MOVSP          -4                             
  70412   CPTOPSP        -4, 4                          
  70420   CONST.O        0x00000001                     
  70426   NEQUAL.OO                                     
  70428   JZ             70546                          
  70434   CONST.O        0x00000000                     
  70440   CPTOPSP        -8, 4                          
  70448   ACTION         GetDistanceBetween             
  70453   CONST.F        8.1                            
  70459   LT.FF                                         
  70461   JZ             70540                          
  70467   CONST.F        1                              
  70473   CONST.I        0                              
  70479   CPTOPSP        -12, 4                         
  70487   ACTION         ActionMoveToObject             
  70492   CONST.F        5                              
  70498   CONST.F        1                              
  70504   CONST.I        13                             
  70510   ACTION         ActionPlayAnimation            
  70515   CONST.F        7                              
  70521   CPTOPSP        -8, 4                          
  70529   ACTION         DestroyObject                  
  70534   JMP            70540                          
  70540   JMP            70546                          
  70546   MOVSP          -8                             
  70552   MOVSP          -4                             
  70558   RET                                           
  70560   RSADD.I                                       
  70562   CONST.S        "nDBWSStackGoss"..19           
  70585   CONST.O        0x00000000                     
  70591   ACTION         GetLocalInt                    
  70596   CPDOWNSP       -8, 4                          
  70604   MOVSP          -4                             
  70610   RSADD.S                                       
  70612   RSADD.S                                       
  70614   RSADD.S                                       
  70616   CONST.S        "sGNBListen"                   
  70630   CONST.O        0x00000000                     
  70636   ACTION         GetLocalString                 
  70641   CPDOWNSP       -8, 4                          
  70649   MOVSP          -4                             
  70655   RSADD.I                                       
  70657   CPTOPSP        -8, 4                          
  70665   ACTION         GetStringLength                
  70670   CONST.I        2                              
  70676   SUB.II                                        
  70678   CPTOPSP        -12, 4                         
  70686   ACTION         GetStringLeft                  
  70691   CPDOWNSP       -12, 4                         
  70699   MOVSP          -4                             
  70705   CPTOPSP        -20, 4                         
  70713   CONST.I        0                              
  70719   EQUAL.II                                      
  70721   JZ             71129                          
  70727   CONST.I        1                              
  70733   ACTION         d4                             
  70738   CPDOWNSP       -8, 4                          
  70746   MOVSP          -4                             
  70752   CPTOPSP        -4, 4                          
  70760   CONST.I        1                              
  70766   EQUAL.II                                      
  70768   JZ             70829                          
  70774   CONST.I        0                              
  70780   CONST.S        "I don\'t know a"..34          
  70818   ACTION         ActionSpeakString              
  70823   JMP            71123                          
  70829   NOP                                           
  70831   CPTOPSP        -4, 4                          
  70839   CONST.I        2                              
  70845   EQUAL.II                                      
  70847   JZ             70940                          
  70853   CONST.I        0                              
  70859   CONST.S        "I wonder what "..40           
  70903   CPTOPSP        -16, 4                         
  70911   ADD.SS                                        
  70913   CONST.S        "\' phrases?"                  
  70927   ADD.SS                                        
  70929   ACTION         ActionSpeakString              
  70934   JMP            71123                          
  70940   NOP                                           
  70942   CPTOPSP        -4, 4                          
  70950   CONST.I        3                              
  70956   EQUAL.II                                      
  70958   JZ             71020                          
  70964   CONST.I        0                              
  70970   CONST.S        "I have not hea"..35           
  71009   ACTION         ActionSpeakString              
  71014   JMP            71123                          
  71020   NOP                                           
  71022   CPTOPSP        -4, 4                          
  71030   CONST.I        4                              
  71036   EQUAL.II                                      
  71038   JZ             71123                          
  71044   CONST.I        0                              
  71050   CONST.S        "I have been li"..58           
  71112   ACTION         ActionSpeakString              
  71117   JMP            71123                          
  71123   JMP            71267                          
  71129   NOP                                           
  71131   CPTOPSP        -20, 4                         
  71139   ACTION         Random                         
  71144   CONST.I        1                              
  71150   ADD.II                                        
  71152   CPDOWNSP       -24, 4                         
  71160   MOVSP          -4                             
  71166   CONST.S        "Gossip"                       
  71176   CPTOPSP        -24, 4                         
  71184   ACTION         IntToString                    
  71189   ADD.SS                                        
  71191   CPDOWNSP       -16, 4                         
  71199   MOVSP          -4                             
  71205   CPTOPSP        -12, 4                         
  71213   CONST.O        0x00000000                     
  71219   ACTION         GetLocalString                 
  71224   CPDOWNSP       -20, 4                         
  71232   MOVSP          -4                             
  71238   CONST.I        0                              
  71244   CPTOPSP        -12, 4                         
  71252   CPTOPSP        -24, 4                         
  71260   ADD.SS                                        
  71262   ACTION         ActionSpeakString              
  71267   MOVSP          -20                            
  71273   RET                                           
  71275   RSADD.S                                       
  71277   CONST.S        ""                             
  71281   CPDOWNSP       -8, 4                          
  71289   MOVSP          -4                             
  71295   CONST.I        4                              
  71301   CPTOPSP        -12, 4                         
  71309   ACTION         GetStringLeft                  
  71314   CONST.S        "SGOS"                         
  71322   EQUAL.SS                                      
  71324   JZ             71384                          
  71330   CPTOPSP        -8, 4                          
  71338   ACTION         GetStringLength                
  71343   CONST.I        4                              
  71349   SUB.II                                        
  71351   CPTOPSP        -12, 4                         
  71359   ACTION         GetStringRight                 
  71364   CPDOWNSP       -8, 4                          
  71372   MOVSP          -4                             
  71378   JMP            71434                          
  71384   NOP                                           
  71386   CPTOPSP        -8, 4                          
  71394   ACTION         GetStringLength                
  71399   CONST.I        2                              
  71405   SUB.II                                        
  71407   CPTOPSP        -12, 4                         
  71415   ACTION         GetStringRight                 
  71420   CPDOWNSP       -8, 4                          
  71428   MOVSP          -4                             
  71434   CONST.I        112670                         
  71440   CPTOPSP        -8, 4                          
  71448   CONST.S        "**"                           
  71454   ADD.SS                                        
  71456   CONST.O        0x00000000                     
  71462   ACTION         SetListenPattern               
  71467   CPTOPSP        -4, 4                          
  71475   CONST.S        "**"                           
  71481   ADD.SS                                        
  71483   CONST.S        "sGNBListen"                   
  71497   CONST.O        0x00000000                     
  71503   ACTION         SetLocalString                 
  71508   MOVSP          -4                             
  71514   MOVSP          -4                             
  71520   RET                                           
  71522   RSADD.S                                       
  71524   CONST.S        ""                             
  71528   CPDOWNSP       -8, 4                          
  71536   MOVSP          -4                             
  71542   CONST.I        4                              
  71548   CPTOPSP        -12, 4                         
  71556   ACTION         GetStringLeft                  
  71561   CONST.S        "SFAC"                         
  71569   EQUAL.SS                                      
  71571   JZ             71631                          
  71577   CPTOPSP        -8, 4                          
  71585   ACTION         GetStringLength                
  71590   CONST.I        4                              
  71596   SUB.II                                        
  71598   CPTOPSP        -12, 4                         
  71606   ACTION         GetStringRight                 
  71611   CPDOWNSP       -8, 4                          
  71619   MOVSP          -4                             
  71625   JMP            71681                          
  71631   NOP                                           
  71633   CPTOPSP        -8, 4                          
  71641   ACTION         GetStringLength                
  71646   CONST.I        2                              
  71652   SUB.II                                        
  71654   CPTOPSP        -12, 4                         
  71662   ACTION         GetStringRight                 
  71667   CPDOWNSP       -8, 4                          
  71675   MOVSP          -4                             
  71681   RSADD.I                                       
  71683   CPTOPSP        -8, 4                          
  71691   ACTION         StringToInt                    
  71696   CPDOWNSP       -8, 4                          
  71704   MOVSP          -4                             
  71710   RSADD.F                                       
  71712   CPTOPSP        -8, 4                          
  71720   ACTION         IntToFloat                     
  71725   CPDOWNSP       -8, 4                          
  71733   MOVSP          -4                             
  71739   STORESTATE.E0  60, 16                         
  71749   JMP            71770                          
  71755   CPTOPSP        -4, 4                          
  71763   ACTION         SetFacing                      
  71768   RET                                           
  71770   ACTION         ActionDoCommand                
  71775   MOVSP          -12                            
  71781   MOVSP          -4                             
  71787   RET                                           
  71789   RSADD.S                                       
  71791   CPTOPSP        -8, 4                          
  71799   CPDOWNSP       -8, 4                          
  71807   MOVSP          -4                             
  71813   CPTOPSP        -4, 4                          
  71821   ACTION         GetStringLength                
  71826   CONST.I        2                              
  71832   SUB.II                                        
  71834   CPTOPSP        -8, 4                          
  71842   ACTION         GetStringRight                 
  71847   CPDOWNSP       -8, 4                          
  71855   MOVSP          -4                             
  71861   RSADD.O                                       
  71863   CONST.I        1                              
  71869   CONST.O        0x00000000                     
  71875   CPTOPSP        -16, 4                         
  71883   ACTION         GetNearestObjectByTag          
  71888   CPDOWNSP       -8, 4                          
  71896   MOVSP          -4                             
  71902   CONST.I        0                              
  71908   JZ             71977                          
  71914   CONST.O        0x00000000                     
  71920   ACTION         GetTag                         
  71925   CONST.S        " Combat with:"                
  71942   ADD.SS                                        
  71944   CONST.I        0                              
  71950   CPTOPSP        -12, 4                         
  71958   ACTION         GetName                        
  71963   ADD.SS                                        
  71965   JSR            21544                          
  71971   JMP            71977                          
  71977   CPTOPSP        -4, 4                          
  71985   CONST.O        0x00000001                     
  71991   NEQUAL.OO                                     
  71993   JZ             72220                          
  71999   CPTOPSP        -4, 4                          
  72007   ACTION         GetObjectType                  
  72012   CONST.I        1                              
  72018   EQUAL.II                                      
  72020   CPTOPSP        -4, 4                          
  72028   JZ             72063                          
  72034   CPTOPSP        -8, 4                          
  72042   CONST.O        0x00000000                     
  72048   ACTION         GetDistanceBetween             
  72053   CONST.F        10                             
  72059   LT.FF                                         
  72061   LOGAND.II                                     
  72063   JZ             72214                          
  72069   CONST.F        180                            
  72075   CONST.I        0                              
  72081   CONST.O        0x00000000                     
  72087   CPTOPSP        -16, 4                         
  72095   ACTION         SetIsTemporaryEnemy            
  72100   CONST.F        180                            
  72106   CONST.I        0                              
  72112   CPTOPSP        -12, 4                         
  72120   CONST.O        0x00000000                     
  72126   ACTION         SetIsTemporaryEnemy            
  72131   CONST.I        0                              
  72137   CPTOPSP        -8, 4                          
  72145   ACTION         ActionAttack                   
  72150   CPTOPSP        -4, 4                          
  72158   CONST.S        "oEnemy"                       
  72168   CONST.O        0x00000000                     
  72174   ACTION         SetLocalObject                 
  72179   CONST.O        0x00000000                     
  72185   CONST.S        "oEnemy"                       
  72195   CPTOPSP        -12, 4                         
  72203   ACTION         SetLocalObject                 
  72208   JMP            72214                          
  72214   JMP            72220                          
  72220   MOVSP          -8                             
  72226   MOVSP          -4                             
  72232   RET                                           
  72234   RSADD.S                                       
  72236   CONST.I        1                              
  72242   CPTOPSP        -12, 4                         
  72250   ACTION         GetStringRight                 
  72255   CPDOWNSP       -8, 4                          
  72263   MOVSP          -4                             
  72269   RSADD.S                                       
  72271   CONST.S        ""                             
  72275   CPDOWNSP       -8, 4                          
  72283   MOVSP          -4                             
  72289   CPTOPSP        -8, 4                          
  72297   CONST.S        "0"                            
  72302   EQUAL.SS                                      
  72304   JZ             72558                          
  72310   CONST.I        1                              
  72316   ACTION         d4                             
  72321   CPTOPSP        -4, 4                          
  72329   CONST.I        1                              
  72335   EQUAL.II                                      
  72337   JNZ            72415                          
  72343   CPTOPSP        -4, 4                          
  72351   CONST.I        2                              
  72357   EQUAL.II                                      
  72359   JNZ            72448                          
  72365   CPTOPSP        -4, 4                          
  72373   CONST.I        3                              
  72379   EQUAL.II                                      
  72381   JNZ            72478                          
  72387   CPTOPSP        -4, 4                          
  72395   CONST.I        4                              
  72401   EQUAL.II                                      
  72403   JNZ            72512                          
  72409   JMP            72546                          
  72415   CONST.S        "nw_badger"                    
  72428   CPDOWNSP       -12, 4                         
  72436   MOVSP          -4                             
  72442   JMP            72546                          
  72448   CONST.S        "nw_bat"                       
  72458   CPDOWNSP       -12, 4                         
  72466   MOVSP          -4                             
  72472   JMP            72546                          
  72478   CONST.S        "nw_btlfire"                   
  72492   CPDOWNSP       -12, 4                         
  72500   MOVSP          -4                             
  72506   JMP            72546                          
  72512   CONST.S        "nw_goblina"                   
  72526   CPDOWNSP       -12, 4                         
  72534   MOVSP          -4                             
  72540   JMP            72546                          
  72546   MOVSP          -4                             
  72552   JMP            75133                          
  72558   NOP                                           
  72560   CPTOPSP        -8, 4                          
  72568   CONST.S        "1"                            
  72573   EQUAL.SS                                      
  72575   JZ             72821                          
  72581   CONST.I        1                              
  72587   ACTION         d4                             
  72592   CPTOPSP        -4, 4                          
  72600   CONST.I        1                              
  72606   EQUAL.II                                      
  72608   JNZ            72686                          
  72614   CPTOPSP        -4, 4                          
  72622   CONST.I        2                              
  72628   EQUAL.II                                      
  72630   JNZ            72716                          
  72636   CPTOPSP        -4, 4                          
  72644   CONST.I        3                              
  72650   EQUAL.II                                      
  72652   JNZ            72748                          
  72658   CPTOPSP        -4, 4                          
  72666   CONST.I        4                              
  72672   EQUAL.II                                      
  72674   JNZ            72779                          
  72680   JMP            72809                          
  72686   CONST.S        "nw_dog"                       
  72696   CPDOWNSP       -12, 4                         
  72704   MOVSP          -4                             
  72710   JMP            72809                          
  72716   CONST.S        "nw_nixie"                     
  72728   CPDOWNSP       -12, 4                         
  72736   MOVSP          -4                             
  72742   JMP            72809                          
  72748   CONST.S        "nw_wolf"                      
  72759   CPDOWNSP       -12, 4                         
  72767   MOVSP          -4                             
  72773   JMP            72809                          
  72779   CONST.S        "nw_dog"                       
  72789   CPDOWNSP       -12, 4                         
  72797   MOVSP          -4                             
  72803   JMP            72809                          
  72809   MOVSP          -4                             
  72815   JMP            75133                          
  72821   NOP                                           
  72823   CPTOPSP        -8, 4                          
  72831   CONST.S        "2"                            
  72836   EQUAL.SS                                      
  72838   JZ             73098                          
  72844   CONST.I        1                              
  72850   ACTION         d4                             
  72855   CPTOPSP        -4, 4                          
  72863   CONST.I        1                              
  72869   EQUAL.II                                      
  72871   JNZ            72949                          
  72877   CPTOPSP        -4, 4                          
  72885   CONST.I        2                              
  72891   EQUAL.II                                      
  72893   JNZ            72981                          
  72899   CPTOPSP        -4, 4                          
  72907   CONST.I        3                              
  72913   EQUAL.II                                      
  72915   JNZ            73016                          
  72921   CPTOPSP        -4, 4                          
  72929   CONST.I        4                              
  72935   EQUAL.II                                      
  72937   JNZ            73050                          
  72943   JMP            73086                          
  72949   CONST.S        "nw_pixie"                     
  72961   CPDOWNSP       -12, 4                         
  72969   MOVSP          -4                             
  72975   JMP            73086                          
  72981   CONST.S        "nw_bearblck"                  
  72996   CPDOWNSP       -12, 4                         
  73004   MOVSP          -4                             
  73010   JMP            73086                          
  73016   CONST.S        "nw_mepdust"                   
  73030   CPDOWNSP       -12, 4                         
  73038   MOVSP          -4                             
  73044   JMP            73086                          
  73050   CONST.S        "nw_btlfire02"                 
  73066   CPDOWNSP       -12, 4                         
  73074   MOVSP          -4                             
  73080   JMP            73086                          
  73086   MOVSP          -4                             
  73092   JMP            75133                          
  73098   NOP                                           
  73100   CPTOPSP        -8, 4                          
  73108   CONST.S        "3"                            
  73113   EQUAL.SS                                      
  73115   JZ             73367                          
  73121   CONST.I        1                              
  73127   ACTION         d4                             
  73132   CPTOPSP        -4, 4                          
  73140   CONST.I        1                              
  73146   EQUAL.II                                      
  73148   JNZ            73226                          
  73154   CPTOPSP        -4, 4                          
  73162   CONST.I        2                              
  73168   EQUAL.II                                      
  73170   JNZ            73258                          
  73176   CPTOPSP        -4, 4                          
  73184   CONST.I        3                              
  73190   EQUAL.II                                      
  73192   JNZ            73288                          
  73198   CPTOPSP        -4, 4                          
  73206   CONST.I        4                              
  73212   EQUAL.II                                      
  73214   JNZ            73319                          
  73220   JMP            73355                          
  73226   CONST.S        "nw_nymph"                     
  73238   CPDOWNSP       -12, 4                         
  73246   MOVSP          -4                             
  73252   JMP            73355                          
  73258   CONST.S        "nw_imp"                       
  73268   CPDOWNSP       -12, 4                         
  73276   MOVSP          -4                             
  73282   JMP            73355                          
  73288   CONST.S        "nw_worg"                      
  73299   CPDOWNSP       -12, 4                         
  73307   MOVSP          -4                             
  73313   JMP            73355                          
  73319   CONST.S        "nw_spidgiant"                 
  73335   CPDOWNSP       -12, 4                         
  73343   MOVSP          -4                             
  73349   JMP            73355                          
  73355   MOVSP          -4                             
  73361   JMP            75133                          
  73367   NOP                                           
  73369   CPTOPSP        -8, 4                          
  73377   CONST.S        "4"                            
  73382   EQUAL.SS                                      
  73384   JZ             73643                          
  73390   CONST.I        1                              
  73396   ACTION         d4                             
  73401   CPTOPSP        -4, 4                          
  73409   CONST.I        1                              
  73415   EQUAL.II                                      
  73417   JNZ            73495                          
  73423   CPTOPSP        -4, 4                          
  73431   CONST.I        2                              
  73437   EQUAL.II                                      
  73439   JNZ            73526                          
  73445   CPTOPSP        -4, 4                          
  73453   CONST.I        3                              
  73459   EQUAL.II                                      
  73461   JNZ            73561                          
  73467   CPTOPSP        -4, 4                          
  73475   CONST.I        4                              
  73481   EQUAL.II                                      
  73483   JNZ            73596                          
  73489   JMP            73631                          
  73495   CONST.S        "nw_lion"                      
  73506   CPDOWNSP       -12, 4                         
  73514   MOVSP          -4                             
  73520   JMP            73631                          
  73526   CONST.S        "nw_fenhound"                  
  73541   CPDOWNSP       -12, 4                         
  73549   MOVSP          -4                             
  73555   JMP            73631                          
  73561   CONST.S        "nw_ettercap"                  
  73576   CPDOWNSP       -12, 4                         
  73584   MOVSP          -4                             
  73590   JMP            73631                          
  73596   CONST.S        "nw_minotaur"                  
  73611   CPDOWNSP       -12, 4                         
  73619   MOVSP          -4                             
  73625   JMP            73631                          
  73631   MOVSP          -4                             
  73637   JMP            75133                          
  73643   NOP                                           
  73645   CPTOPSP        -8, 4                          
  73653   CONST.S        "5"                            
  73658   EQUAL.SS                                      
  73660   JZ             73920                          
  73666   CONST.I        1                              
  73672   ACTION         d4                             
  73677   CPTOPSP        -4, 4                          
  73685   CONST.I        1                              
  73691   EQUAL.II                                      
  73693   JNZ            73771                          
  73699   CPTOPSP        -4, 4                          
  73707   CONST.I        2                              
  73713   EQUAL.II                                      
  73715   JNZ            73806                          
  73721   CPTOPSP        -4, 4                          
  73729   CONST.I        3                              
  73735   EQUAL.II                                      
  73737   JNZ            73841                          
  73743   CPTOPSP        -4, 4                          
  73751   CONST.I        4                              
  73757   EQUAL.II                                      
  73759   JNZ            73876                          
  73765   JMP            73908                          
  73771   CONST.S        "nw_bearbrwn"                  
  73786   CPDOWNSP       -12, 4                         
  73794   MOVSP          -4                             
  73800   JMP            73908                          
  73806   CONST.S        "nw_direwolf"                  
  73821   CPDOWNSP       -12, 4                         
  73829   MOVSP          -4                             
  73835   JMP            73908                          
  73841   CONST.S        "nw_boardire"                  
  73856   CPDOWNSP       -12, 4                         
  73864   MOVSP          -4                             
  73870   JMP            73908                          
  73876   CONST.S        "nw_troll"                     
  73888   CPDOWNSP       -12, 4                         
  73896   MOVSP          -4                             
  73902   JMP            73908                          
  73908   MOVSP          -4                             
  73914   JMP            75133                          
  73920   NOP                                           
  73922   CPTOPSP        -8, 4                          
  73930   CONST.S        "6"                            
  73935   EQUAL.SS                                      
  73937   JZ             74301                          
  73943   CONST.I        1                              
  73949   ACTION         d6                             
  73954   CPTOPSP        -4, 4                          
  73962   CONST.I        1                              
  73968   EQUAL.II                                      
  73970   JNZ            74092                          
  73976   CPTOPSP        -4, 4                          
  73984   CONST.I        2                              
  73990   EQUAL.II                                      
  73992   JNZ            74122                          
  73998   CPTOPSP        -4, 4                          
  74006   CONST.I        3                              
  74012   EQUAL.II                                      
  74014   JNZ            74154                          
  74020   CPTOPSP        -4, 4                          
  74028   CONST.I        4                              
  74034   EQUAL.II                                      
  74036   JNZ            74185                          
  74042   CPTOPSP        -4, 4                          
  74050   CONST.I        5                              
  74056   EQUAL.II                                      
  74058   JNZ            74217                          
  74064   CPTOPSP        -4, 4                          
  74072   CONST.I        6                              
  74078   EQUAL.II                                      
  74080   JNZ            74254                          
  74086   JMP            74289                          
  74092   CONST.S        "nw_air"                       
  74102   CPDOWNSP       -12, 4                         
  74110   MOVSP          -4                             
  74116   JMP            74289                          
  74122   CONST.S        "nw_earth"                     
  74134   CPDOWNSP       -12, 4                         
  74142   MOVSP          -4                             
  74148   JMP            74289                          
  74154   CONST.S        "nw_fire"                      
  74165   CPDOWNSP       -12, 4                         
  74173   MOVSP          -4                             
  74179   JMP            74289                          
  74185   CONST.S        "nw_water"                     
  74197   CPDOWNSP       -12, 4                         
  74205   MOVSP          -4                             
  74211   JMP            74289                          
  74217   CONST.S        "nw_bearkodiak"                
  74234   CPDOWNSP       -12, 4                         
  74242   MOVSP          -4                             
  74248   JMP            74289                          
  74254   CONST.S        "nw_wolfwint"                  
  74269   CPDOWNSP       -12, 4                         
  74277   MOVSP          -4                             
  74283   JMP            74289                          
  74289   MOVSP          -4                             
  74295   JMP            75133                          
  74301   NOP                                           
  74303   CPTOPSP        -8, 4                          
  74311   CONST.S        "7"                            
  74316   EQUAL.SS                                      
  74318   JZ             74577                          
  74324   CONST.I        1                              
  74330   ACTION         d4                             
  74335   CPTOPSP        -4, 4                          
  74343   CONST.I        1                              
  74349   EQUAL.II                                      
  74351   JNZ            74429                          
  74357   CPTOPSP        -4, 4                          
  74365   CONST.I        2                              
  74371   EQUAL.II                                      
  74373   JNZ            74465                          
  74379   CPTOPSP        -4, 4                          
  74387   CONST.I        3                              
  74393   EQUAL.II                                      
  74395   JNZ            74498                          
  74401   CPTOPSP        -4, 4                          
  74409   CONST.I        4                              
  74415   EQUAL.II                                      
  74417   JNZ            74532                          
  74423   JMP            74565                          
  74429   CONST.S        "nw_umberhulk"                 
  74445   CPDOWNSP       -12, 4                         
  74453   MOVSP          -4                             
  74459   JMP            74565                          
  74465   CONST.S        "nw_devour"                    
  74478   CPDOWNSP       -12, 4                         
  74486   MOVSP          -4                             
  74492   JMP            74565                          
  74498   CONST.S        "nw_slaadbl"                   
  74512   CPDOWNSP       -12, 4                         
  74520   MOVSP          -4                             
  74526   JMP            74565                          
  74532   CONST.S        "nw_shadow"                    
  74545   CPDOWNSP       -12, 4                         
  74553   MOVSP          -4                             
  74559   JMP            74565                          
  74565   MOVSP          -4                             
  74571   JMP            75133                          
  74577   NOP                                           
  74579   CPTOPSP        -8, 4                          
  74587   CONST.S        "8"                            
  74592   EQUAL.SS                                      
  74594   JZ             74854                          
  74600   CONST.I        1                              
  74606   ACTION         d4                             
  74611   CPTOPSP        -4, 4                          
  74619   CONST.I        1                              
  74625   EQUAL.II                                      
  74627   JNZ            74705                          
  74633   CPTOPSP        -4, 4                          
  74641   CONST.I        2                              
  74647   EQUAL.II                                      
  74649   JNZ            74740                          
  74655   CPTOPSP        -4, 4                          
  74663   CONST.I        3                              
  74669   EQUAL.II                                      
  74671   JNZ            74772                          
  74677   CPTOPSP        -4, 4                          
  74685   CONST.I        4                              
  74691   EQUAL.II                                      
  74693   JNZ            74807                          
  74699   JMP            74842                          
  74705   CONST.S        "nw_chound01"                  
  74720   CPDOWNSP       -12, 4                         
  74728   MOVSP          -4                             
  74734   JMP            74842                          
  74740   CONST.S        "nw_allip"                     
  74752   CPDOWNSP       -12, 4                         
  74760   MOVSP          -4                             
  74766   JMP            74842                          
  74772   CONST.S        "nw_grayrend"                  
  74787   CPDOWNSP       -12, 4                         
  74795   MOVSP          -4                             
  74801   JMP            74842                          
  74807   CONST.S        "nw_minchief"                  
  74822   CPDOWNSP       -12, 4                         
  74830   MOVSP          -4                             
  74836   JMP            74842                          
  74842   MOVSP          -4                             
  74848   JMP            75133                          
  74854   NOP                                           
  74856   CPTOPSP        -8, 4                          
  74864   CONST.S        "9"                            
  74869   EQUAL.SS                                      
  74871   JZ             75133                          
  74877   CONST.I        1                              
  74883   ACTION         d4                             
  74888   CPTOPSP        -4, 4                          
  74896   CONST.I        1                              
  74902   EQUAL.II                                      
  74904   JNZ            74982                          
  74910   CPTOPSP        -4, 4                          
  74918   CONST.I        2                              
  74924   EQUAL.II                                      
  74926   JNZ            75018                          
  74932   CPTOPSP        -4, 4                          
  74940   CONST.I        3                              
  74946   EQUAL.II                                      
  74948   JNZ            75053                          
  74954   CPTOPSP        -4, 4                          
  74962   CONST.I        4                              
  74968   EQUAL.II                                      
  74970   JNZ            75088                          
  74976   JMP            75121                          
  74982   CONST.S        "nw_dmsucubus"                 
  74998   CPDOWNSP       -12, 4                         
  75006   MOVSP          -4                             
  75012   JMP            75121                          
  75018   CONST.S        "nw_slaadgrn"                  
  75033   CPDOWNSP       -12, 4                         
  75041   MOVSP          -4                             
  75047   JMP            75121                          
  75053   CONST.S        "nw_beardire"                  
  75068   CPDOWNSP       -12, 4                         
  75076   MOVSP          -4                             
  75082   JMP            75121                          
  75088   CONST.S        "nw_minwiz"                    
  75101   CPDOWNSP       -12, 4                         
  75109   MOVSP          -4                             
  75115   JMP            75121                          
  75121   MOVSP          -4                             
  75127   JMP            75133                          
  75133   CPTOPSP        -4, 4                          
  75141   ACTION         GetStringLength                
  75146   CONST.I        4                              
  75152   GT.II                                         
  75154   JZ             75509                          
  75160   RSADD.E0                                      
  75162   CONST.I        0                              
  75168   CONST.F        2                              
  75174   CONST.I        33                             
  75180   CPTOPSP        -20, 4                         
  75188   ACTION         EffectSummonCreature           
  75193   CPDOWNSP       -8, 4                          
  75201   MOVSP          -4                             
  75207   RSADD.F                                       
  75209   RSADD.F                                       
  75211   RSADD.F                                       
  75213   RSADD.E2                                      
  75215   CONST.O        0x00000000                     
  75221   ACTION         GetLocation                    
  75226   CPDOWNSP       -8, 4                          
  75234   MOVSP          -4                             
  75240   CONST.O        0x00000000                     
  75246   ACTION         GetPosition                    
  75251   CPDOWNSP       -28, 12                        
  75259   MOVSP          -12                            
  75265   CPTOPSP        -16, 12                        
  75273   DESTRUCT       12, 0, 4                       
  75281   CONST.F        1                              
  75287   ADD.FF                                        
  75289   CPDOWNSP       -20, 4                         
  75297   MOVSP          -4                             
  75303   CPTOPSP        -16, 12                        
  75311   DESTRUCT       12, 4, 4                       
  75319   CONST.F        1                              
  75325   ADD.FF                                        
  75327   CPDOWNSP       -16, 4                         
  75335   MOVSP          -4                             
  75341   RSADD.E2                                      
  75343   CONST.O        0x00000000                     
  75349   ACTION         GetFacing                      
  75354   CPTOPSP        -24, 12                        
  75362   CONST.O        0x00000000                     
  75368   ACTION         GetArea                        
  75373   ACTION         Location                       
  75378   CPDOWNSP       -8, 4                          
  75386   MOVSP          -4                             
  75392   CONST.F        2                              
  75398   CPTOPSP        -8, 4                          
  75406   CPTOPSP        -32, 4                         
  75414   CONST.I        1                              
  75420   ACTION         ApplyEffectAtLocation          
  75425   RSADD.O                                       
  75427   CONST.S        ""                             
  75431   CONST.I        1                              
  75437   CPTOPSP        -16, 4                         
  75445   CPTOPSP        -44, 4                         
  75453   CONST.I        1                              
  75459   ACTION         CreateObject                   
  75464   CPDOWNSP       -8, 4                          
  75472   MOVSP          -4                             
  75478   CONST.O        0x00000000                     
  75484   CPTOPSP        -8, 4                          
  75492   ACTION         ChangeFaction                  
  75497   MOVSP          -28                            
  75503   JMP            75509                          
  75509   MOVSP          -8                             
  75515   MOVSP          -4                             
  75521   RET                                           
  75523   RSADD.I                                       
  75525   CONST.I        1                              
  75531   CPTOPSP        -12, 4                         
  75539   ACTION         GetStringRight                 
  75544   ACTION         StringToInt                    
  75549   CPDOWNSP       -8, 4                          
  75557   MOVSP          -4                             
  75563   RSADD.S                                       
  75565   CONST.S        "sSayString"                   
  75579   CPTOPSP        -12, 4                         
  75587   ACTION         IntToString                    
  75592   ADD.SS                                        
  75594   CPDOWNSP       -8, 4                          
  75602   MOVSP          -4                             
  75608   RSADD.S                                       
  75610   CPTOPSP        -8, 4                          
  75618   CONST.O        0x00000000                     
  75624   ACTION         GetLocalString                 
  75629   CPDOWNSP       -8, 4                          
  75637   MOVSP          -4                             
  75643   CPTOPSP        -4, 4                          
  75651   ACTION         GetStringLength                
  75656   CONST.I        1                              
  75662   LT.II                                         
  75664   JZ             75835                          
  75670   CONST.S        "VAR_"                         
  75678   CONST.O        0x00000000                     
  75684   ACTION         GetTag                         
  75689   ADD.SS                                        
  75691   CONST.S        "_"                            
  75696   ADD.SS                                        
  75698   CPTOPSP        -16, 4                         
  75706   ACTION         IntToString                    
  75711   ADD.SS                                        
  75713   CPDOWNSP       -12, 4                         
  75721   MOVSP          -4                             
  75727   RSADD.O                                       
  75729   CONST.I        0                              
  75735   CPTOPSP        -16, 4                         
  75743   ACTION         GetObjectByTag                 
  75748   CPDOWNSP       -8, 4                          
  75756   MOVSP          -4                             
  75762   CPTOPSP        -4, 4                          
  75770   CONST.O        0x00000001                     
  75776   NEQUAL.OO                                     
  75778   JZ             75823                          
  75784   CONST.I        0                              
  75790   CPTOPSP        -8, 4                          
  75798   ACTION         GetName                        
  75803   CPDOWNSP       -12, 4                         
  75811   MOVSP          -4                             
  75817   JMP            75823                          
  75823   MOVSP          -4                             
  75829   JMP            75835                          
  75835   CONST.I        0                              
  75841   CPTOPSP        -8, 4                          
  75849   ACTION         ActionSpeakString              
  75854   MOVSP          -12                            
  75860   MOVSP          -4                             
  75866   RET                                           
  75868   RSADD.I                                       
  75870   CONST.I        1                              
  75876   CONST.I        3                              
  75882   CPTOPSP        -16, 4                         
  75890   ACTION         GetStringRight                 
  75895   ACTION         GetStringLeft                  
  75900   ACTION         StringToInt                    
  75905   CPDOWNSP       -8, 4                          
  75913   MOVSP          -4                             
  75919   RSADD.I                                       
  75921   CONST.I        2                              
  75927   CPTOPSP        -16, 4                         
  75935   ACTION         GetStringRight                 
  75940   ACTION         StringToInt                    
  75945   CPDOWNSP       -8, 4                          
  75953   MOVSP          -4                             
  75959   RSADD.S                                       
  75961   CONST.S        "nNPCActionVar"                
  75978   CPTOPSP        -16, 4                         
  75986   ACTION         IntToString                    
  75991   ADD.SS                                        
  75993   CPDOWNSP       -8, 4                          
  76001   MOVSP          -4                             
  76007   RSADD.I                                       
  76009   CPTOPSP        -8, 4                          
  76017   CONST.O        0x00000000                     
  76023   ACTION         GetLocalInt                    
  76028   CPDOWNSP       -8, 4                          
  76036   MOVSP          -4                             
  76042   CPTOPSP        -4, 4                          
  76050   CPTOPSP        -16, 4                         
  76058   SUB.II                                        
  76060   CPDOWNSP       -8, 4                          
  76068   MOVSP          -4                             
  76074   CPTOPSP        -4, 4                          
  76082   CONST.I        0                              
  76088   LT.II                                         
  76090   JZ             76122                          
  76096   CONST.I        0                              
  76102   CPDOWNSP       -8, 4                          
  76110   MOVSP          -4                             
  76116   JMP            76122                          
  76122   CPTOPSP        -4, 4                          
  76130   CPTOPSP        -12, 4                         
  76138   CONST.O        0x00000000                     
  76144   ACTION         SetLocalInt                    
  76149   MOVSP          -16                            
  76155   MOVSP          -4                             
  76161   RET                                           
  76163   RSADD.S                                       
  76165   CONST.S        ""                             
  76169   CPDOWNSP       -8, 4                          
  76177   MOVSP          -4                             
  76183   CONST.I        0                              
  76189   JZ             76240                          
  76195   CONST.O        0x00000000                     
  76201   ACTION         GetTag                         
  76206   CONST.S        "[VFX]:"                       
  76216   ADD.SS                                        
  76218   CPTOPSP        -16, 4                         
  76226   ADD.SS                                        
  76228   JSR            21544                          
  76234   JMP            76240                          
  76240   CONST.I        3                              
  76246   CPTOPSP        -16, 4                         
  76254   ACTION         GetStringLeft                  
  76259   CONST.S        "VFX"                          
  76266   EQUAL.SS                                      
  76268   JZ             76328                          
  76274   CPTOPSP        -12, 4                         
  76282   ACTION         GetStringLength                
  76287   CONST.I        3                              
  76293   SUB.II                                        
  76295   CPTOPSP        -16, 4                         
  76303   ACTION         GetStringRight                 
  76308   CPDOWNSP       -8, 4                          
  76316   MOVSP          -4                             
  76322   JMP            76565                          
  76328   NOP                                           
  76330   CONST.I        4                              
  76336   CPTOPSP        -16, 4                         
  76344   ACTION         GetStringLeft                  
  76349   CONST.S        "RVFX"                         
  76357   EQUAL.SS                                      
  76359   JZ             76419                          
  76365   CPTOPSP        -12, 4                         
  76373   ACTION         GetStringLength                
  76378   CONST.I        4                              
  76384   SUB.II                                        
  76386   CPTOPSP        -16, 4                         
  76394   ACTION         GetStringRight                 
  76399   CPDOWNSP       -8, 4                          
  76407   MOVSP          -4                             
  76413   JMP            76565                          
  76419   NOP                                           
  76421   CONST.I        2                              
  76427   CPTOPSP        -16, 4                         
  76435   ACTION         GetStringLeft                  
  76440   CONST.S        "VF"                           
  76446   EQUAL.SS                                      
  76448   CPTOPSP        -4, 4                          
  76456   JZ             76476                          
  76462   CPTOPSP        -4, 4                          
  76470   JMP            76503                          
  76476   CONST.I        2                              
  76482   CPTOPSP        -20, 4                         
  76490   ACTION         GetStringLeft                  
  76495   CONST.S        "RV"                           
  76501   EQUAL.SS                                      
  76503   LOGOR.II                                      
  76505   JZ             76565                          
  76511   CPTOPSP        -12, 4                         
  76519   ACTION         GetStringLength                
  76524   CONST.I        2                              
  76530   SUB.II                                        
  76532   CPTOPSP        -16, 4                         
  76540   ACTION         GetStringRight                 
  76545   CPDOWNSP       -8, 4                          
  76553   MOVSP          -4                             
  76559   JMP            76565                          
  76565   RSADD.I                                       
  76567   CPTOPSP        -8, 4                          
  76575   ACTION         StringToInt                    
  76580   CPDOWNSP       -8, 4                          
  76588   MOVSP          -4                             
  76594   CONST.I        0                              
  76600   JZ             76673                          
  76606   CONST.S        "  nVFX:"                      
  76617   CPTOPSP        -8, 4                          
  76625   ACTION         IntToString                    
  76630   ADD.SS                                        
  76632   CONST.S        " nState:"                     
  76644   ADD.SS                                        
  76646   CPTOPSP        -16, 4                         
  76654   ACTION         IntToString                    
  76659   ADD.SS                                        
  76661   JSR            21544                          
  76667   JMP            76673                          
  76673   RSADD.E0                                      
  76675   CONST.I        0                              
  76681   CPTOPSP        -12, 4                         
  76689   ACTION         EffectVisualEffect             
  76694   CPDOWNSP       -8, 4                          
  76702   MOVSP          -4                             
  76708   CPTOPSP        -4, 4                          
  76716   ACTION         GetIsEffectValid               
  76721   JZ             76926                          
  76727   CPTOPSP        -16, 4                         
  76735   CONST.I        0                              
  76741   EQUAL.II                                      
  76743   JZ             76887                          
  76749   RSADD.E0                                      
  76751   CONST.O        0x00000000                     
  76757   ACTION         GetFirstEffect                 
  76762   CPDOWNSP       -8, 4                          
  76770   MOVSP          -4                             
  76776   CPTOPSP        -8, 4                          
  76784   ACTION         GetIsEffectValid               
  76789   JZ             76875                          
  76795   CONST.O        0x00000000                     
  76801   ACTION         GetNextEffect                  
  76806   CPDOWNSP       -8, 4                          
  76814   MOVSP          -4                             
  76820   CPTOPSP        -4, 4                          
  76828   CPTOPSP        -12, 4                         
  76836   EQUAL.E0E0                                    
  76838   JZ             76869                          
  76844   CPTOPSP        -4, 4                          
  76852   CONST.O        0x00000000                     
  76858   ACTION         RemoveEffect                   
  76863   JMP            76869                          
  76869   JMP            76776                          
  76875   MOVSP          -4                             
  76881   JMP            76920                          
  76887   NOP                                           
  76889   CONST.F        5                              
  76895   CONST.O        0x00000000                     
  76901   CPTOPSP        -12, 4                         
  76909   CONST.I        1                              
  76915   ACTION         ApplyEffectToObject            
  76920   JMP            76926                          
  76926   MOVSP          -12                            
  76932   MOVSP          -8                             
  76938   RET                                           
  76940   RSADD.I                                       
  76942   CONST.I        1                              
  76948   CONST.I        3                              
  76954   CPTOPSP        -16, 4                         
  76962   ACTION         GetStringRight                 
  76967   ACTION         GetStringLeft                  
  76972   ACTION         StringToInt                    
  76977   CPDOWNSP       -8, 4                          
  76985   MOVSP          -4                             
  76991   RSADD.I                                       
  76993   CONST.I        2                              
  76999   CPTOPSP        -16, 4                         
  77007   ACTION         GetStringRight                 
  77012   ACTION         StringToInt                    
  77017   CPDOWNSP       -8, 4                          
  77025   MOVSP          -4                             
  77031   RSADD.S                                       
  77033   CONST.S        "nNPCActionVar"                
  77050   CPTOPSP        -16, 4                         
  77058   ACTION         IntToString                    
  77063   ADD.SS                                        
  77065   CPDOWNSP       -8, 4                          
  77073   MOVSP          -4                             
  77079   CPTOPSP        -8, 4                          
  77087   CPTOPSP        -8, 4                          
  77095   CONST.O        0x00000000                     
  77101   ACTION         SetLocalInt                    
  77106   MOVSP          -12                            
  77112   MOVSP          -4                             
  77118   RET                                           
  77120   RSADD.I                                       
  77122   CONST.I        1                              
  77128   CONST.I        3                              
  77134   CPTOPSP        -16, 4                         
  77142   ACTION         GetStringRight                 
  77147   ACTION         GetStringLeft                  
  77152   ACTION         StringToInt                    
  77157   CPDOWNSP       -8, 4                          
  77165   MOVSP          -4                             
  77171   RSADD.I                                       
  77173   CONST.I        2                              
  77179   CPTOPSP        -16, 4                         
  77187   ACTION         GetStringRight                 
  77192   ACTION         StringToInt                    
  77197   CPDOWNSP       -8, 4                          
  77205   MOVSP          -4                             
  77211   RSADD.S                                       
  77213   CONST.S        "nNPCActionVar"                
  77230   CPTOPSP        -16, 4                         
  77238   ACTION         IntToString                    
  77243   ADD.SS                                        
  77245   CPDOWNSP       -8, 4                          
  77253   MOVSP          -4                             
  77259   CPTOPSP        -4, 4                          
  77267   CONST.O        0x00000000                     
  77273   ACTION         GetLocalInt                    
  77278   CPTOPSP        -12, 4                         
  77286   ADD.II                                        
  77288   CPTOPSP        -8, 4                          
  77296   CONST.O        0x00000000                     
  77302   ACTION         SetLocalInt                    
  77307   MOVSP          -12                            
  77313   MOVSP          -4                             
  77319   RET                                           
  77321   RSADD.I                                       
  77323   CONST.I        1                              
  77329   CONST.I        3                              
  77335   CPTOPSP        -16, 4                         
  77343   ACTION         GetStringRight                 
  77348   ACTION         GetStringLeft                  
  77353   ACTION         StringToInt                    
  77358   CPDOWNSP       -8, 4                          
  77366   MOVSP          -4                             
  77372   RSADD.I                                       
  77374   CONST.I        2                              
  77380   CPTOPSP        -16, 4                         
  77388   ACTION         GetStringRight                 
  77393   ACTION         StringToInt                    
  77398   CPDOWNSP       -8, 4                          
  77406   MOVSP          -4                             
  77412   RSADD.S                                       
  77414   CONST.S        "nNPCActionVar"                
  77431   CPTOPSP        -16, 4                         
  77439   ACTION         IntToString                    
  77444   ADD.SS                                        
  77446   CPDOWNSP       -8, 4                          
  77454   MOVSP          -4                             
  77460   CPTOPSP        -4, 4                          
  77468   CONST.O        0x00000000                     
  77474   ACTION         GetLocalInt                    
  77479   CPTOPSP        -12, 4                         
  77487   NEQUAL.II                                     
  77489   JZ             77569                          
  77495   CONST.I        0                              
  77501   CONST.S        "nDoAnotherComm"..17           
  77522   CONST.O        0x00000000                     
  77528   ACTION         SetLocalInt                    
  77533   CONST.S        ""                             
  77537   CONST.S        "sGNBActions"                  
  77552   CONST.O        0x00000000                     
  77558   ACTION         SetLocalString                 
  77563   JMP            77569                          
  77569   MOVSP          -12                            
  77575   MOVSP          -4                             
  77581   RET                                           
  77583   RSADD.I                                       
  77585   CONST.I        1                              
  77591   CPTOPSP        -12, 4                         
  77599   ACTION         GetStringRight                 
  77604   ACTION         StringToInt                    
  77609   CPDOWNSP       -8, 4                          
  77617   MOVSP          -4                             
  77623   RSADD.S                                       
  77625   CONST.S        "nNPCActionVar"                
  77642   CPTOPSP        -12, 4                         
  77650   ACTION         IntToString                    
  77655   ADD.SS                                        
  77657   CPDOWNSP       -8, 4                          
  77665   MOVSP          -4                             
  77671   RSADD.I                                       
  77673   CONST.I        1                              
  77679   CPDOWNSP       -8, 4                          
  77687   MOVSP          -4                             
  77693   RSADD.I                                       
  77695   CPTOPSP        -12, 4                         
  77703   CONST.O        0x00000000                     
  77709   ACTION         GetLocalInt                    
  77714   CPDOWNSP       -8, 4                          
  77722   MOVSP          -4                             
  77728   RSADD.I                                       
  77730   CONST.I        0                              
  77736   CPDOWNSP       -8, 4                          
  77744   MOVSP          -4                             
  77750   RSADD.O                                       
  77752   RSADD.O                                       
  77754   CONST.F        5                              
  77760   CPTOPSP        -24, 4                         
  77768   CONST.O        0x00000000                     
  77774   CONST.S        "**"                           
  77780   CONST.I        1                              
  77786   JSR            23460                          
  77792   CPDOWNSP       -8, 4                          
  77800   MOVSP          -4                             
  77806   CPTOPSP        -4, 4                          
  77814   CONST.O        0x00000001                     
  77820   NEQUAL.OO                                     
  77822   JZ             77986                          
  77828   CPTOPSP        -20, 4                         
  77836   CPTOPSP        -8, 4                          
  77844   ACTION         GetLocalInt                    
  77849   CPTOPSP        -12, 4                         
  77857   GT.II                                         
  77859   JZ             77906                          
  77865   CPTOPSP        -20, 4                         
  77873   CPTOPSP        -8, 4                          
  77881   ACTION         GetLocalInt                    
  77886   CPDOWNSP       -12, 4                         
  77894   MOVSP          -4                             
  77900   JMP            77906                          
  77906   CPTOPSP        -16, 4                         
  77914   INCSP.I        -20                            
  77920   MOVSP          -4                             
  77926   RSADD.O                                       
  77928   CONST.F        5                              
  77934   CPTOPSP        -24, 4                         
  77942   CONST.O        0x00000000                     
  77948   CONST.S        "**"                           
  77954   CONST.I        1                              
  77960   JSR            23460                          
  77966   CPDOWNSP       -8, 4                          
  77974   MOVSP          -4                             
  77980   JMP            77806                          
  77986   CPTOPSP        -8, 4                          
  77994   CPTOPSP        -16, 4                         
  78002   GT.II                                         
  78004   JZ             78043                          
  78010   CPTOPSP        -8, 4                          
  78018   CPTOPSP        -24, 4                         
  78026   CONST.O        0x00000000                     
  78032   ACTION         SetLocalInt                    
  78037   JMP            78043                          
  78043   MOVSP          -24                            
  78049   MOVSP          -4                             
  78055   RET                                           
  78057   RSADD.S                                       
  78059   CPTOPSP        -8, 4                          
  78067   CPDOWNSP       -8, 4                          
  78075   MOVSP          -4                             
  78081   RSADD.S                                       
  78083   RSADD.S                                       
  78085   RSADD.S                                       
  78087   RSADD.F                                       
  78089   RSADD.I                                       
  78091   CONST.I        0                              
  78097   CPDOWNSP       -8, 4                          
  78105   MOVSP          -4                             
  78111   CONST.I        2                              
  78117   CPTOPSP        -28, 4                         
  78125   ACTION         GetStringLeft                  
  78130   CONST.S        "WT"                           
  78136   EQUAL.SS                                      
  78138   JZ             78198                          
  78144   CPTOPSP        -24, 4                         
  78152   ACTION         GetStringLength                
  78157   CONST.I        2                              
  78163   SUB.II                                        
  78165   CPTOPSP        -28, 4                         
  78173   ACTION         GetStringRight                 
  78178   CPDOWNSP       -28, 4                         
  78186   MOVSP          -4                             
  78192   JMP            78248                          
  78198   NOP                                           
  78200   CPTOPSP        -24, 4                         
  78208   ACTION         GetStringLength                
  78213   CONST.I        4                              
  78219   SUB.II                                        
  78221   CPTOPSP        -28, 4                         
  78229   ACTION         GetStringRight                 
  78234   CPDOWNSP       -28, 4                         
  78242   MOVSP          -4                             
  78248   CPTOPSP        -24, 4                         
  78256   ACTION         GetStringLength                
  78261   CONST.I        0                              
  78267   GT.II                                         
  78269   JZ             78505                          
  78275   CONST.I        1                              
  78281   CPTOPSP        -28, 4                         
  78289   ACTION         GetStringLeft                  
  78294   CONST.S        "/"                            
  78299   EQUAL.SS                                      
  78301   JZ             78333                          
  78307   CPTOPSP        -4, 4                          
  78315   INCSP.I        -8                             
  78321   MOVSP          -4                             
  78327   JMP            78451                          
  78333   NOP                                           
  78335   CPTOPSP        -4, 4                          
  78343   CONST.I        0                              
  78349   EQUAL.II                                      
  78351   JZ             78406                          
  78357   CPTOPSP        -20, 4                         
  78365   CONST.I        1                              
  78371   CPTOPSP        -32, 4                         
  78379   ACTION         GetStringLeft                  
  78384   ADD.SS                                        
  78386   CPDOWNSP       -24, 4                         
  78394   MOVSP          -4                             
  78400   JMP            78451                          
  78406   NOP                                           
  78408   CPTOPSP        -16, 4                         
  78416   CONST.I        1                              
  78422   CPTOPSP        -32, 4                         
  78430   ACTION         GetStringLeft                  
  78435   ADD.SS                                        
  78437   CPDOWNSP       -20, 4                         
  78445   MOVSP          -4                             
  78451   CPTOPSP        -24, 4                         
  78459   ACTION         GetStringLength                
  78464   CONST.I        1                              
  78470   SUB.II                                        
  78472   CPTOPSP        -28, 4                         
  78480   ACTION         GetStringRight                 
  78485   CPDOWNSP       -28, 4                         
  78493   MOVSP          -4                             
  78499   JMP            78248                          
  78505   CPTOPSP        -20, 4                         
  78513   CONST.S        "."                            
  78518   ADD.SS                                        
  78520   CPTOPSP        -20, 4                         
  78528   ADD.SS                                        
  78530   CPDOWNSP       -16, 4                         
  78538   MOVSP          -4                             
  78544   CPTOPSP        -12, 4                         
  78552   ACTION         StringToFloat                  
  78557   CPDOWNSP       -12, 4                         
  78565   MOVSP          -4                             
  78571   CPTOPSP        -8, 4                          
  78579   ACTION         ActionWait                     
  78584   CPTOPSP        -8, 4                          
  78592   CONST.F        6                              
  78598   DIV.FF                                        
  78600   ACTION         FloatToInt                     
  78605   CPDOWNSP       -8, 4                          
  78613   MOVSP          -4                             
  78619   CPTOPSP        -4, 4                          
  78627   CONST.S        "nGNBMaxHB"                    
  78640   CONST.O        0x00000000                     
  78646   ACTION         SetLocalInt                    
  78651   MOVSP          -24                            
  78657   MOVSP          -4                             
  78663   RET                                           
  78665   CONST.I        0                              
  78671   JZ             78722                          
  78677   CONST.O        0x00000000                     
  78683   ACTION         GetTag                         
  78688   CONST.S        ":[WP]:"                       
  78698   ADD.SS                                        
  78700   CPTOPSP        -8, 4                          
  78708   ADD.SS                                        
  78710   JSR            21544                          
  78716   JMP            78722                          
  78722   RSADD.S                                       
  78724   RSADD.S                                       
  78726   CPTOPSP        -12, 4                         
  78734   ACTION         GetStringLength                
  78739   CONST.I        2                              
  78745   SUB.II                                        
  78747   CPTOPSP        -16, 4                         
  78755   ACTION         GetStringRight                 
  78760   CPDOWNSP       -8, 4                          
  78768   MOVSP          -4                             
  78774   CPTOPSP        -4, 4                          
  78782   ACTION         GetStringLength                
  78787   CONST.I        0                              
  78793   GT.II                                         
  78795   JZ             78967                          
  78801   CONST.I        1                              
  78807   CPTOPSP        -8, 4                          
  78815   ACTION         GetStringLeft                  
  78820   CONST.S        "."                            
  78825   EQUAL.SS                                      
  78827   JZ             78868                          
  78833   CPTOPSP        -8, 4                          
  78841   CONST.S        "_"                            
  78846   ADD.SS                                        
  78848   CPDOWNSP       -12, 4                         
  78856   MOVSP          -4                             
  78862   JMP            78913                          
  78868   NOP                                           
  78870   CPTOPSP        -8, 4                          
  78878   CONST.I        1                              
  78884   CPTOPSP        -12, 4                         
  78892   ACTION         GetStringLeft                  
  78897   ADD.SS                                        
  78899   CPDOWNSP       -12, 4                         
  78907   MOVSP          -4                             
  78913   CPTOPSP        -4, 4                          
  78921   ACTION         GetStringLength                
  78926   CONST.I        1                              
  78932   SUB.II                                        
  78934   CPTOPSP        -8, 4                          
  78942   ACTION         GetStringRight                 
  78947   CPDOWNSP       -8, 4                          
  78955   MOVSP          -4                             
  78961   JMP            78774                          
  78967   CONST.I        0                              
  78973   JZ             79008                          
  78979   CONST.S        "  >"                          
  78986   CPTOPSP        -12, 4                         
  78994   ADD.SS                                        
  78996   JSR            21544                          
  79002   JMP            79008                          
  79008   CPTOPSP        -8, 4                          
  79016   CONST.S        "sGNBDTag"                     
  79028   CONST.O        0x00000000                     
  79034   ACTION         SetLocalString                 
  79039   MOVSP          -8                             
  79045   MOVSP          -4                             
  79051   RET                                           
  79053   RSADD.S                                       
  79055   CONST.S        "sNPCActCloth"                 
  79071   CONST.I        1                              
  79077   CPTOPSP        -16, 4                         
  79085   ACTION         GetStringRight                 
  79090   ADD.SS                                        
  79092   CPDOWNSP       -8, 4                          
  79100   MOVSP          -4                             
  79106   RSADD.S                                       
  79108   CPTOPSP        -8, 4                          
  79116   CONST.O        0x00000000                     
  79122   ACTION         GetLocalString                 
  79127   CPDOWNSP       -8, 4                          
  79135   MOVSP          -4                             
  79141   CPTOPSP        -4, 4                          
  79149   ACTION         GetStringLength                
  79154   CONST.I        2                              
  79160   GT.II                                         
  79162   JZ             79457                          
  79168   RSADD.O                                       
  79170   CONST.O        0x00000000                     
  79176   CONST.I        1                              
  79182   ACTION         GetItemInSlot                  
  79187   CPDOWNSP       -8, 4                          
  79195   MOVSP          -4                             
  79201   CPTOPSP        -8, 4                          
  79209   CONST.S        "NONE"                         
  79217   NEQUAL.SS                                     
  79219   JZ             79371                          
  79225   RSADD.O                                       
  79227   CONST.S        ""                             
  79231   CONST.I        1                              
  79237   CONST.O        0x00000000                     
  79243   CPTOPSP        -24, 4                         
  79251   ACTION         CreateItemOnObject             
  79256   CPDOWNSP       -8, 4                          
  79264   MOVSP          -4                             
  79270   CPTOPSP        -4, 4                          
  79278   CONST.O        0x00000001                     
  79284   NEQUAL.OO                                     
  79286   JZ             79359                          
  79292   CONST.I        1                              
  79298   CPTOPSP        -8, 4                          
  79306   ACTION         ActionEquipItem                
  79311   STORESTATE.E0  60, 20                         
  79321   JMP            79348                          
  79327   CONST.F        0                              
  79333   CPTOPSP        -12, 4                         
  79341   ACTION         DestroyObject                  
  79346   RET                                           
  79348   ACTION         ActionDoCommand                
  79353   JMP            79359                          
  79359   MOVSP          -4                             
  79365   JMP            79445                          
  79371   NOP                                           
  79373   CPTOPSP        -8, 4                          
  79381   CONST.S        "NONE"                         
  79389   EQUAL.SS                                      
  79391   JZ             79445                          
  79397   STORESTATE.E0  60, 16                         
  79407   JMP            79434                          
  79413   CONST.F        0                              
  79419   CPTOPSP        -8, 4                          
  79427   ACTION         DestroyObject                  
  79432   RET                                           
  79434   ACTION         ActionDoCommand                
  79439   JMP            79445                          
  79445   MOVSP          -4                             
  79451   JMP            79457                          
  79457   MOVSP          -8                             
  79463   MOVSP          -4                             
  79469   RET                                           
  79471   RSADD.I                                       
  79473   CPTOPSP        -8, 4                          
  79481   ACTION         GetStringLength                
  79486   CONST.I        2                              
  79492   SUB.II                                        
  79494   CPTOPSP        -12, 4                         
  79502   ACTION         GetStringRight                 
  79507   ACTION         StringToInt                    
  79512   CPDOWNSP       -8, 4                          
  79520   MOVSP          -4                             
  79526   RSADD.S                                       
  79528   CONST.S        "sGNBActions"                  
  79543   CONST.O        0x00000000                     
  79549   ACTION         GetLocalString                 
  79554   CPDOWNSP       -8, 4                          
  79562   MOVSP          -4                             
  79568   RSADD.S                                       
  79570   CPTOPSP        -8, 4                          
  79578   CPDOWNSP       -8, 4                          
  79586   MOVSP          -4                             
  79592   RSADD.S                                       
  79594   RSADD.S                                       
  79596   RSADD.I                                       
  79598   CPTOPSP        -24, 4                         
  79606   ACTION         Random                         
  79611   CONST.I        1                              
  79617   ADD.II                                        
  79619   CPDOWNSP       -8, 4                          
  79627   MOVSP          -4                             
  79633   RSADD.I                                       
  79635   CONST.I        0                              
  79641   CPDOWNSP       -8, 4                          
  79649   MOVSP          -4                             
  79655   CPTOPSP        -4, 4                          
  79663   CPTOPSP        -12, 4                         
  79671   LT.II                                         
  79673   JZ             79773                          
  79679   RSADD.S                                       
  79681   CPTOPSP        -24, 4                         
  79689   JSR            20410                          
  79695   CPDOWNSP       -20, 4                         
  79703   MOVSP          -4                             
  79709   RSADD.S                                       
  79711   CPTOPSP        -20, 4                         
  79719   CPTOPSP        -28, 4                         
  79727   JSR            20668                          
  79733   CPDOWNSP       -24, 4                         
  79741   MOVSP          -4                             
  79747   CPTOPSP        -4, 4                          
  79755   INCSP.I        -8                             
  79761   MOVSP          -4                             
  79767   JMP            79655                          
  79773   CPTOPSP        -24, 4                         
  79781   CPDOWNSP       -24, 4                         
  79789   MOVSP          -4                             
  79795   CONST.I        0                              
  79801   CPDOWNSP       -8, 4                          
  79809   MOVSP          -4                             
  79815   CONST.I        0                              
  79821   JZ             79887                          
  79827   CONST.O        0x00000000                     
  79833   ACTION         GetTag                         
  79838   CONST.S        " RANDOM COMMAN"..16           
  79858   ADD.SS                                        
  79860   CPTOPSP        -32, 4                         
  79868   ACTION         IntToString                    
  79873   ADD.SS                                        
  79875   JSR            21544                          
  79881   JMP            79887                          
  79887   CPTOPSP        -4, 4                          
  79895   CPTOPSP        -32, 4                         
  79903   LT.II                                         
  79905   JZ             80060                          
  79911   RSADD.S                                       
  79913   CPTOPSP        -24, 4                         
  79921   JSR            20410                          
  79927   CPDOWNSP       -16, 4                         
  79935   MOVSP          -4                             
  79941   RSADD.S                                       
  79943   CPTOPSP        -16, 4                         
  79951   CPTOPSP        -28, 4                         
  79959   JSR            20668                          
  79965   CPDOWNSP       -24, 4                         
  79973   MOVSP          -4                             
  79979   CPTOPSP        -4, 4                          
  79987   INCSP.I        -8                             
  79993   MOVSP          -4                             
  79999   CONST.I        0                              
  80005   JZ             80054                          
  80011   CPTOPSP        -4, 4                          
  80019   ACTION         IntToString                    
  80024   CONST.S        ": "                           
  80030   ADD.SS                                        
  80032   CPTOPSP        -16, 4                         
  80040   ADD.SS                                        
  80042   JSR            21544                          
  80048   JMP            80054                          
  80054   JMP            79887                          
  80060   CPTOPSP        -16, 4                         
  80068   CONST.S        "."                            
  80073   ADD.SS                                        
  80075   CPTOPSP        -24, 4                         
  80083   ADD.SS                                        
  80085   CPDOWNSP       -24, 4                         
  80093   MOVSP          -4                             
  80099   CONST.I        0                              
  80105   JZ             80147                          
  80111   CONST.S        "  COMMAND:"                   
  80125   CPTOPSP        -20, 4                         
  80133   ADD.SS                                        
  80135   JSR            21544                          
  80141   JMP            80147                          
  80147   CPTOPSP        -20, 4                         
  80155   CONST.S        "sGNBActions"                  
  80170   CONST.O        0x00000000                     
  80176   ACTION         SetLocalString                 
  80181   MOVSP          -28                            
  80187   MOVSP          -4                             
  80193   RET                                           
  80195   RSADD.S                                       
  80197   CONST.S        ""                             
  80201   CPDOWNSP       -8, 4                          
  80209   MOVSP          -4                             
  80215   RSADD.S                                       
  80217   CONST.S        ""                             
  80221   CPDOWNSP       -8, 4                          
  80229   MOVSP          -4                             
  80235   RSADD.S                                       
  80237   CONST.S        ""                             
  80241   CPDOWNSP       -8, 4                          
  80249   MOVSP          -4                             
  80255   RSADD.S                                       
  80257   CPTOPSP        -20, 4                         
  80265   CPDOWNSP       -8, 4                          
  80273   MOVSP          -4                             
  80279   CPTOPSP        -4, 4                          
  80287   ACTION         GetStringLength                
  80292   CONST.I        1                              
  80298   SUB.II                                        
  80300   CPTOPSP        -8, 4                          
  80308   ACTION         GetStringRight                 
  80313   CPDOWNSP       -8, 4                          
  80321   MOVSP          -4                             
  80327   CONST.I        1                              
  80333   CPTOPSP        -8, 4                          
  80341   ACTION         GetStringLeft                  
  80346   CPDOWNSP       -20, 4                         
  80354   MOVSP          -4                             
  80360   CPTOPSP        -4, 4                          
  80368   ACTION         GetStringLength                
  80373   CONST.I        1                              
  80379   SUB.II                                        
  80381   CPTOPSP        -8, 4                          
  80389   ACTION         GetStringRight                 
  80394   CPDOWNSP       -8, 4                          
  80402   MOVSP          -4                             
  80408   CONST.I        1                              
  80414   CPTOPSP        -8, 4                          
  80422   ACTION         GetStringLeft                  
  80427   CONST.S        "/"                            
  80432   NEQUAL.SS                                     
  80434   CPTOPSP        -4, 4                          
  80442   JZ             80471                          
  80448   CPTOPSP        -8, 4                          
  80456   ACTION         GetStringLength                
  80461   CONST.I        0                              
  80467   GT.II                                         
  80469   LOGAND.II                                     
  80471   JZ             80574                          
  80477   CPTOPSP        -12, 4                         
  80485   CONST.I        1                              
  80491   CPTOPSP        -12, 4                         
  80499   ACTION         GetStringLeft                  
  80504   ADD.SS                                        
  80506   CPDOWNSP       -16, 4                         
  80514   MOVSP          -4                             
  80520   CPTOPSP        -4, 4                          
  80528   ACTION         GetStringLength                
  80533   CONST.I        1                              
  80539   SUB.II                                        
  80541   CPTOPSP        -8, 4                          
  80549   ACTION         GetStringRight                 
  80554   CPDOWNSP       -8, 4                          
  80562   MOVSP          -4                             
  80568   JMP            80408                          
  80574   CONST.I        1                              
  80580   CPTOPSP        -8, 4                          
  80588   ACTION         GetStringLeft                  
  80593   CONST.S        "/"                            
  80598   EQUAL.SS                                      
  80600   CPTOPSP        -4, 4                          
  80608   JZ             80637                          
  80614   CPTOPSP        -8, 4                          
  80622   ACTION         GetStringLength                
  80627   CONST.I        1                              
  80633   GT.II                                         
  80635   LOGAND.II                                     
  80637   JZ             81227                          
  80643   CPTOPSP        -4, 4                          
  80651   ACTION         GetStringLength                
  80656   CONST.I        1                              
  80662   SUB.II                                        
  80664   CPTOPSP        -8, 4                          
  80672   ACTION         GetStringRight                 
  80677   CPDOWNSP       -8, 4                          
  80685   MOVSP          -4                             
  80691   CPTOPSP        -4, 4                          
  80699   ACTION         GetStringLength                
  80704   CONST.I        0                              
  80710   NEQUAL.II                                     
  80712   JZ             80815                          
  80718   CPTOPSP        -8, 4                          
  80726   CONST.I        1                              
  80732   CPTOPSP        -12, 4                         
  80740   ACTION         GetStringLeft                  
  80745   ADD.SS                                        
  80747   CPDOWNSP       -12, 4                         
  80755   MOVSP          -4                             
  80761   CPTOPSP        -4, 4                          
  80769   ACTION         GetStringLength                
  80774   CONST.I        1                              
  80780   SUB.II                                        
  80782   CPTOPSP        -8, 4                          
  80790   ACTION         GetStringRight                 
  80795   CPDOWNSP       -8, 4                          
  80803   MOVSP          -4                             
  80809   JMP            80691                          
  80815   CPTOPSP        -16, 4                         
  80823   CONST.S        "I"                            
  80828   EQUAL.SS                                      
  80830   JZ             80874                          
  80836   CPTOPSP        -8, 4                          
  80844   ACTION         StringToInt                    
  80849   CPTOPSP        -16, 4                         
  80857   CONST.O        0x00000000                     
  80863   ACTION         SetLocalInt                    
  80868   JMP            81221                          
  80874   NOP                                           
  80876   CPTOPSP        -16, 4                         
  80884   CONST.S        "S"                            
  80889   EQUAL.SS                                      
  80891   JZ             80930                          
  80897   CPTOPSP        -8, 4                          
  80905   CPTOPSP        -16, 4                         
  80913   CONST.O        0x00000000                     
  80919   ACTION         SetLocalString                 
  80924   JMP            81221                          
  80930   NOP                                           
  80932   CPTOPSP        -16, 4                         
  80940   CONST.S        "R"                            
  80945   EQUAL.SS                                      
  80947   JZ             81034                          
  80953   RSADD.I                                       
  80955   CPTOPSP        -12, 4                         
  80963   ACTION         StringToInt                    
  80968   ACTION         Random                         
  80973   CONST.I        1                              
  80979   ADD.II                                        
  80981   CPDOWNSP       -8, 4                          
  80989   MOVSP          -4                             
  80995   CPTOPSP        -4, 4                          
  81003   CPTOPSP        -20, 4                         
  81011   CONST.O        0x00000000                     
  81017   ACTION         SetLocalInt                    
  81022   MOVSP          -4                             
  81028   JMP            81221                          
  81034   NOP                                           
  81036   CPTOPSP        -16, 4                         
  81044   CONST.S        "i"                            
  81049   EQUAL.SS                                      
  81051   JZ             81101                          
  81057   CPTOPSP        -8, 4                          
  81065   CONST.O        0x00000000                     
  81071   ACTION         GetLocalInt                    
  81076   CPTOPSP        -16, 4                         
  81084   CONST.O        0x00000000                     
  81090   ACTION         SetLocalInt                    
  81095   JMP            81221                          
  81101   NOP                                           
  81103   CPTOPSP        -16, 4                         
  81111   CONST.S        "s"                            
  81116   EQUAL.SS                                      
  81118   JZ             81168                          
  81124   CPTOPSP        -8, 4                          
  81132   CONST.O        0x00000000                     
  81138   ACTION         GetLocalString                 
  81143   CPTOPSP        -16, 4                         
  81151   CONST.O        0x00000000                     
  81157   ACTION         SetLocalString                 
  81162   JMP            81221                          
  81168   NOP                                           
  81170   CPTOPSP        -16, 4                         
  81178   CONST.S        "H"                            
  81183   EQUAL.SS                                      
  81185   JZ             81221                          
  81191   ACTION         GetTimeHour                    
  81196   CPTOPSP        -16, 4                         
  81204   CONST.O        0x00000000                     
  81210   ACTION         SetLocalInt                    
  81215   JMP            81221                          
  81221   JMP            81227                          
  81227   CONST.I        0                              
  81233   JZ             81324                          
  81239   CONST.O        0x00000000                     
  81245   ACTION         GetTag                         
  81250   CONST.S        ":SET:"                        
  81259   ADD.SS                                        
  81261   CPTOPSP        -20, 4                         
  81269   ADD.SS                                        
  81271   CONST.S        "("                            
  81276   ADD.SS                                        
  81278   CPTOPSP        -16, 4                         
  81286   ADD.SS                                        
  81288   CONST.S        ","                            
  81293   ADD.SS                                        
  81295   CPTOPSP        -12, 4                         
  81303   ADD.SS                                        
  81305   CONST.S        ")"                            
  81310   ADD.SS                                        
  81312   JSR            21544                          
  81318   JMP            81324                          
  81324   MOVSP          -16                            
  81330   MOVSP          -4                             
  81336   RET                                           
  81338   RSADD.S                                       
  81340   CONST.S        ""                             
  81344   CPDOWNSP       -8, 4                          
  81352   MOVSP          -4                             
  81358   RSADD.S                                       
  81360   CONST.S        ""                             
  81364   CPDOWNSP       -8, 4                          
  81372   MOVSP          -4                             
  81378   RSADD.S                                       
  81380   CONST.S        ""                             
  81384   CPDOWNSP       -8, 4                          
  81392   MOVSP          -4                             
  81398   RSADD.S                                       
  81400   CPTOPSP        -20, 4                         
  81408   CPDOWNSP       -8, 4                          
  81416   MOVSP          -4                             
  81422   CPTOPSP        -4, 4                          
  81430   ACTION         GetStringLength                
  81435   CONST.I        1                              
  81441   SUB.II                                        
  81443   CPTOPSP        -8, 4                          
  81451   ACTION         GetStringRight                 
  81456   CPDOWNSP       -8, 4                          
  81464   MOVSP          -4                             
  81470   CONST.I        1                              
  81476   CPTOPSP        -8, 4                          
  81484   ACTION         GetStringLeft                  
  81489   CPDOWNSP       -20, 4                         
  81497   MOVSP          -4                             
  81503   CPTOPSP        -4, 4                          
  81511   ACTION         GetStringLength                
  81516   CONST.I        1                              
  81522   SUB.II                                        
  81524   CPTOPSP        -8, 4                          
  81532   ACTION         GetStringRight                 
  81537   CPDOWNSP       -8, 4                          
  81545   MOVSP          -4                             
  81551   CONST.I        1                              
  81557   CPTOPSP        -8, 4                          
  81565   ACTION         GetStringLeft                  
  81570   CONST.S        "/"                            
  81575   NEQUAL.SS                                     
  81577   CPTOPSP        -4, 4                          
  81585   JZ             81614                          
  81591   CPTOPSP        -8, 4                          
  81599   ACTION         GetStringLength                
  81604   CONST.I        0                              
  81610   GT.II                                         
  81612   LOGAND.II                                     
  81614   JZ             81717                          
  81620   CPTOPSP        -12, 4                         
  81628   CONST.I        1                              
  81634   CPTOPSP        -12, 4                         
  81642   ACTION         GetStringLeft                  
  81647   ADD.SS                                        
  81649   CPDOWNSP       -16, 4                         
  81657   MOVSP          -4                             
  81663   CPTOPSP        -4, 4                          
  81671   ACTION         GetStringLength                
  81676   CONST.I        1                              
  81682   SUB.II                                        
  81684   CPTOPSP        -8, 4                          
  81692   ACTION         GetStringRight                 
  81697   CPDOWNSP       -8, 4                          
  81705   MOVSP          -4                             
  81711   JMP            81551                          
  81717   CONST.I        1                              
  81723   CPTOPSP        -8, 4                          
  81731   ACTION         GetStringLeft                  
  81736   CONST.S        "/"                            
  81741   EQUAL.SS                                      
  81743   CPTOPSP        -4, 4                          
  81751   JZ             81780                          
  81757   CPTOPSP        -8, 4                          
  81765   ACTION         GetStringLength                
  81770   CONST.I        1                              
  81776   GT.II                                         
  81778   LOGAND.II                                     
  81780   JZ             82198                          
  81786   CPTOPSP        -4, 4                          
  81794   ACTION         GetStringLength                
  81799   CONST.I        1                              
  81805   SUB.II                                        
  81807   CPTOPSP        -8, 4                          
  81815   ACTION         GetStringRight                 
  81820   CPDOWNSP       -8, 4                          
  81828   MOVSP          -4                             
  81834   CPTOPSP        -4, 4                          
  81842   ACTION         GetStringLength                
  81847   CONST.I        0                              
  81853   NEQUAL.II                                     
  81855   JZ             81958                          
  81861   CPTOPSP        -8, 4                          
  81869   CONST.I        1                              
  81875   CPTOPSP        -12, 4                         
  81883   ACTION         GetStringLeft                  
  81888   ADD.SS                                        
  81890   CPDOWNSP       -12, 4                         
  81898   MOVSP          -4                             
  81904   CPTOPSP        -4, 4                          
  81912   ACTION         GetStringLength                
  81917   CONST.I        1                              
  81923   SUB.II                                        
  81925   CPTOPSP        -8, 4                          
  81933   ACTION         GetStringRight                 
  81938   CPDOWNSP       -8, 4                          
  81946   MOVSP          -4                             
  81952   JMP            81834                          
  81958   CPTOPSP        -16, 4                         
  81966   CONST.S        "I"                            
  81971   EQUAL.SS                                      
  81973   JZ             82115                          
  81979   CONST.I        0                              
  81985   JZ             82056                          
  81991   CONST.S        "INTEGER:"                     
  82003   CPTOPSP        -16, 4                         
  82011   CONST.O        0x00000000                     
  82017   ACTION         GetLocalInt                    
  82022   CPTOPSP        -16, 4                         
  82030   ACTION         StringToInt                    
  82035   ADD.II                                        
  82037   ACTION         IntToString                    
  82042   ADD.SS                                        
  82044   JSR            21544                          
  82050   JMP            82056                          
  82056   CPTOPSP        -12, 4                         
  82064   CONST.O        0x00000000                     
  82070   ACTION         GetLocalInt                    
  82075   CPTOPSP        -12, 4                         
  82083   ACTION         StringToInt                    
  82088   ADD.II                                        
  82090   CPTOPSP        -16, 4                         
  82098   CONST.O        0x00000000                     
  82104   ACTION         SetLocalInt                    
  82109   JMP            82192                          
  82115   NOP                                           
  82117   CPTOPSP        -16, 4                         
  82125   CONST.S        "S"                            
  82130   EQUAL.SS                                      
  82132   JZ             82192                          
  82138   CPTOPSP        -12, 4                         
  82146   CONST.O        0x00000000                     
  82152   ACTION         GetLocalString                 
  82157   CPTOPSP        -12, 4                         
  82165   ADD.SS                                        
  82167   CPTOPSP        -16, 4                         
  82175   CONST.O        0x00000000                     
  82181   ACTION         SetLocalString                 
  82186   JMP            82192                          
  82192   JMP            82198                          
  82198   CONST.I        0                              
  82204   JZ             82294                          
  82210   CONST.O        0x00000000                     
  82216   ACTION         GetTag                         
  82221   CONST.S        ":AD:"                         
  82229   ADD.SS                                        
  82231   CPTOPSP        -20, 4                         
  82239   ADD.SS                                        
  82241   CONST.S        "("                            
  82246   ADD.SS                                        
  82248   CPTOPSP        -16, 4                         
  82256   ADD.SS                                        
  82258   CONST.S        ","                            
  82263   ADD.SS                                        
  82265   CPTOPSP        -12, 4                         
  82273   ADD.SS                                        
  82275   CONST.S        ")"                            
  82280   ADD.SS                                        
  82282   JSR            21544                          
  82288   JMP            82294                          
  82294   MOVSP          -16                            
  82300   MOVSP          -4                             
  82306   RET                                           
  82308   RSADD.S                                       
  82310   CONST.S        ""                             
  82314   CPDOWNSP       -8, 4                          
  82322   MOVSP          -4                             
  82328   RSADD.S                                       
  82330   CONST.S        ""                             
  82334   CPDOWNSP       -8, 4                          
  82342   MOVSP          -4                             
  82348   RSADD.S                                       
  82350   CONST.S        ""                             
  82354   CPDOWNSP       -8, 4                          
  82362   MOVSP          -4                             
  82368   RSADD.S                                       
  82370   CPTOPSP        -20, 4                         
  82378   CPDOWNSP       -8, 4                          
  82386   MOVSP          -4                             
  82392   CPTOPSP        -4, 4                          
  82400   ACTION         GetStringLength                
  82405   CONST.I        1                              
  82411   SUB.II                                        
  82413   CPTOPSP        -8, 4                          
  82421   ACTION         GetStringRight                 
  82426   CPDOWNSP       -8, 4                          
  82434   MOVSP          -4                             
  82440   CONST.I        1                              
  82446   CPTOPSP        -8, 4                          
  82454   ACTION         GetStringLeft                  
  82459   CPDOWNSP       -20, 4                         
  82467   MOVSP          -4                             
  82473   CPTOPSP        -4, 4                          
  82481   ACTION         GetStringLength                
  82486   CONST.I        1                              
  82492   SUB.II                                        
  82494   CPTOPSP        -8, 4                          
  82502   ACTION         GetStringRight                 
  82507   CPDOWNSP       -8, 4                          
  82515   MOVSP          -4                             
  82521   CONST.I        1                              
  82527   CPTOPSP        -8, 4                          
  82535   ACTION         GetStringLeft                  
  82540   CONST.S        "/"                            
  82545   NEQUAL.SS                                     
  82547   CPTOPSP        -4, 4                          
  82555   JZ             82584                          
  82561   CPTOPSP        -8, 4                          
  82569   ACTION         GetStringLength                
  82574   CONST.I        0                              
  82580   GT.II                                         
  82582   LOGAND.II                                     
  82584   JZ             82687                          
  82590   CPTOPSP        -12, 4                         
  82598   CONST.I        1                              
  82604   CPTOPSP        -12, 4                         
  82612   ACTION         GetStringLeft                  
  82617   ADD.SS                                        
  82619   CPDOWNSP       -16, 4                         
  82627   MOVSP          -4                             
  82633   CPTOPSP        -4, 4                          
  82641   ACTION         GetStringLength                
  82646   CONST.I        1                              
  82652   SUB.II                                        
  82654   CPTOPSP        -8, 4                          
  82662   ACTION         GetStringRight                 
  82667   CPDOWNSP       -8, 4                          
  82675   MOVSP          -4                             
  82681   JMP            82521                          
  82687   CONST.I        1                              
  82693   CPTOPSP        -8, 4                          
  82701   ACTION         GetStringLeft                  
  82706   CONST.S        "/"                            
  82711   EQUAL.SS                                      
  82713   CPTOPSP        -4, 4                          
  82721   JZ             82750                          
  82727   CPTOPSP        -8, 4                          
  82735   ACTION         GetStringLength                
  82740   CONST.I        1                              
  82746   GT.II                                         
  82748   LOGAND.II                                     
  82750   JZ             83014                          
  82756   CPTOPSP        -4, 4                          
  82764   ACTION         GetStringLength                
  82769   CONST.I        1                              
  82775   SUB.II                                        
  82777   CPTOPSP        -8, 4                          
  82785   ACTION         GetStringRight                 
  82790   CPDOWNSP       -8, 4                          
  82798   MOVSP          -4                             
  82804   CPTOPSP        -4, 4                          
  82812   ACTION         GetStringLength                
  82817   CONST.I        0                              
  82823   NEQUAL.II                                     
  82825   JZ             82928                          
  82831   CPTOPSP        -8, 4                          
  82839   CONST.I        1                              
  82845   CPTOPSP        -12, 4                         
  82853   ACTION         GetStringLeft                  
  82858   ADD.SS                                        
  82860   CPDOWNSP       -12, 4                         
  82868   MOVSP          -4                             
  82874   CPTOPSP        -4, 4                          
  82882   ACTION         GetStringLength                
  82887   CONST.I        1                              
  82893   SUB.II                                        
  82895   CPTOPSP        -8, 4                          
  82903   ACTION         GetStringRight                 
  82908   CPDOWNSP       -8, 4                          
  82916   MOVSP          -4                             
  82922   JMP            82804                          
  82928   CPTOPSP        -16, 4                         
  82936   CONST.S        "I"                            
  82941   EQUAL.SS                                      
  82943   JZ             83008                          
  82949   CPTOPSP        -12, 4                         
  82957   CONST.O        0x00000000                     
  82963   ACTION         GetLocalInt                    
  82968   CPTOPSP        -12, 4                         
  82976   ACTION         StringToInt                    
  82981   SUB.II                                        
  82983   CPTOPSP        -16, 4                         
  82991   CONST.O        0x00000000                     
  82997   ACTION         SetLocalInt                    
  83002   JMP            83008                          
  83008   JMP            83014                          
  83014   CONST.I        0                              
  83020   JZ             83111                          
  83026   CONST.O        0x00000000                     
  83032   ACTION         GetTag                         
  83037   CONST.S        ":SUB:"                        
  83046   ADD.SS                                        
  83048   CPTOPSP        -20, 4                         
  83056   ADD.SS                                        
  83058   CONST.S        "("                            
  83063   ADD.SS                                        
  83065   CPTOPSP        -16, 4                         
  83073   ADD.SS                                        
  83075   CONST.S        ","                            
  83080   ADD.SS                                        
  83082   CPTOPSP        -12, 4                         
  83090   ADD.SS                                        
  83092   CONST.S        ")"                            
  83097   ADD.SS                                        
  83099   JSR            21544                          
  83105   JMP            83111                          
  83111   MOVSP          -16                            
  83117   MOVSP          -4                             
  83123   RET                                           
  83125   RSADD.S                                       
  83127   CONST.S        ""                             
  83131   CPDOWNSP       -8, 4                          
  83139   MOVSP          -4                             
  83145   RSADD.S                                       
  83147   CONST.S        ""                             
  83151   CPDOWNSP       -8, 4                          
  83159   MOVSP          -4                             
  83165   RSADD.S                                       
  83167   CONST.S        ""                             
  83171   CPDOWNSP       -8, 4                          
  83179   MOVSP          -4                             
  83185   RSADD.S                                       
  83187   CPTOPSP        -20, 4                         
  83195   CPDOWNSP       -8, 4                          
  83203   MOVSP          -4                             
  83209   RSADD.I                                       
  83211   RSADD.I                                       
  83213   RSADD.I                                       
  83215   RSADD.I                                       
  83217   CPTOPSP        -20, 4                         
  83225   ACTION         GetStringLength                
  83230   CONST.I        1                              
  83236   SUB.II                                        
  83238   CPTOPSP        -24, 4                         
  83246   ACTION         GetStringRight                 
  83251   CPDOWNSP       -24, 4                         
  83259   MOVSP          -4                             
  83265   CONST.I        2                              
  83271   CPTOPSP        -24, 4                         
  83279   ACTION         GetStringLeft                  
  83284   CPDOWNSP       -36, 4                         
  83292   MOVSP          -4                             
  83298   CPTOPSP        -20, 4                         
  83306   ACTION         GetStringLength                
  83311   CONST.I        2                              
  83317   SUB.II                                        
  83319   CPTOPSP        -24, 4                         
  83327   ACTION         GetStringRight                 
  83332   CPDOWNSP       -24, 4                         
  83340   MOVSP          -4                             
  83346   CONST.I        1                              
  83352   CPTOPSP        -24, 4                         
  83360   ACTION         GetStringLeft                  
  83365   CONST.S        "/"                            
  83370   NEQUAL.SS                                     
  83372   CPTOPSP        -4, 4                          
  83380   JZ             83409                          
  83386   CPTOPSP        -24, 4                         
  83394   ACTION         GetStringLength                
  83399   CONST.I        0                              
  83405   GT.II                                         
  83407   LOGAND.II                                     
  83409   JZ             83512                          
  83415   CPTOPSP        -28, 4                         
  83423   CONST.I        1                              
  83429   CPTOPSP        -28, 4                         
  83437   ACTION         GetStringLeft                  
  83442   ADD.SS                                        
  83444   CPDOWNSP       -32, 4                         
  83452   MOVSP          -4                             
  83458   CPTOPSP        -20, 4                         
  83466   ACTION         GetStringLength                
  83471   CONST.I        1                              
  83477   SUB.II                                        
  83479   CPTOPSP        -24, 4                         
  83487   ACTION         GetStringRight                 
  83492   CPDOWNSP       -24, 4                         
  83500   MOVSP          -4                             
  83506   JMP            83346                          
  83512   CONST.I        1                              
  83518   CPTOPSP        -24, 4                         
  83526   ACTION         GetStringLeft                  
  83531   CONST.S        "/"                            
  83536   EQUAL.SS                                      
  83538   JZ             83598                          
  83544   CPTOPSP        -20, 4                         
  83552   ACTION         GetStringLength                
  83557   CONST.I        1                              
  83563   SUB.II                                        
  83565   CPTOPSP        -24, 4                         
  83573   ACTION         GetStringRight                 
  83578   CPDOWNSP       -24, 4                         
  83586   MOVSP          -4                             
  83592   JMP            83598                          
  83598   CPTOPSP        -20, 4                         
  83606   ACTION         GetStringLength                
  83611   CONST.I        0                              
  83617   NEQUAL.II                                     
  83619   JZ             83722                          
  83625   CPTOPSP        -24, 4                         
  83633   CONST.I        1                              
  83639   CPTOPSP        -28, 4                         
  83647   ACTION         GetStringLeft                  
  83652   ADD.SS                                        
  83654   CPDOWNSP       -28, 4                         
  83662   MOVSP          -4                             
  83668   CPTOPSP        -20, 4                         
  83676   ACTION         GetStringLength                
  83681   CONST.I        1                              
  83687   SUB.II                                        
  83689   CPTOPSP        -24, 4                         
  83697   ACTION         GetStringRight                 
  83702   CPDOWNSP       -24, 4                         
  83710   MOVSP          -4                             
  83716   JMP            83598                          
  83722   RSADD.I                                       
  83724   CONST.I        1                              
  83730   CPDOWNSP       -8, 4                          
  83738   MOVSP          -4                             
  83744   CONST.I        0                              
  83750   JZ             83859                          
  83756   CONST.O        0x00000000                     
  83762   ACTION         GetTag                         
  83767   CONST.S        " IF:"                         
  83775   ADD.SS                                        
  83777   CPTOPSP        -40, 4                         
  83785   ADD.SS                                        
  83787   CONST.S        ",\'"                          
  83793   ADD.SS                                        
  83795   CPTOPSP        -36, 4                         
  83803   ADD.SS                                        
  83805   CONST.S        "\',"                          
  83811   ADD.SS                                        
  83813   CPTOPSP        -32, 4                         
  83821   ADD.SS                                        
  83823   CONST.S        "  sWork="                     
  83835   ADD.SS                                        
  83837   CPTOPSP        -28, 4                         
  83845   ADD.SS                                        
  83847   JSR            21544                          
  83853   JMP            83859                          
  83859   CPTOPSP        -36, 4                         
  83867   CONST.S        "IE"                           
  83873   EQUAL.SS                                      
  83875   JZ             83953                          
  83881   CPTOPSP        -32, 4                         
  83889   CONST.O        0x00000000                     
  83895   ACTION         GetLocalInt                    
  83900   CPTOPSP        -32, 4                         
  83908   ACTION         StringToInt                    
  83913   EQUAL.II                                      
  83915   JZ             83947                          
  83921   CONST.I        0                              
  83927   CPDOWNSP       -8, 4                          
  83935   MOVSP          -4                             
  83941   JMP            83947                          
  83947   JMP            87666                          
  83953   NOP                                           
  83955   CPTOPSP        -36, 4                         
  83963   CONST.S        "IG"                           
  83969   EQUAL.SS                                      
  83971   JZ             84181                          
  83977   CPTOPSP        -32, 4                         
  83985   CONST.O        0x00000000                     
  83991   ACTION         GetLocalInt                    
  83996   CPTOPSP        -32, 4                         
  84004   ACTION         StringToInt                    
  84009   GT.II                                         
  84011   JZ             84090                          
  84017   CONST.I        0                              
  84023   JZ             84064                          
  84029   CONST.S        "  Condition is"..19           
  84052   JSR            21544                          
  84058   JMP            84064                          
  84064   CONST.I        0                              
  84070   CPDOWNSP       -8, 4                          
  84078   MOVSP          -4                             
  84084   JMP            84090                          
  84090   CONST.I        0                              
  84096   JZ             84175                          
  84102   CONST.S        "  VALUES:"                    
  84115   CPTOPSP        -36, 4                         
  84123   CONST.O        0x00000000                     
  84129   ACTION         GetLocalInt                    
  84134   ACTION         IntToString                    
  84139   ADD.SS                                        
  84141   CONST.S        " sAdd:"                       
  84151   ADD.SS                                        
  84153   CPTOPSP        -32, 4                         
  84161   ADD.SS                                        
  84163   JSR            21544                          
  84169   JMP            84175                          
  84175   JMP            87666                          
  84181   NOP                                           
  84183   CPTOPSP        -36, 4                         
  84191   CONST.S        "IL"                           
  84197   EQUAL.SS                                      
  84199   JZ             84277                          
  84205   CPTOPSP        -32, 4                         
  84213   CONST.O        0x00000000                     
  84219   ACTION         GetLocalInt                    
  84224   CPTOPSP        -32, 4                         
  84232   ACTION         StringToInt                    
  84237   LT.II                                         
  84239   JZ             84271                          
  84245   CONST.I        0                              
  84251   CPDOWNSP       -8, 4                          
  84259   MOVSP          -4                             
  84265   JMP            84271                          
  84271   JMP            87666                          
  84277   NOP                                           
  84279   CPTOPSP        -36, 4                         
  84287   CONST.S        "IN"                           
  84293   EQUAL.SS                                      
  84295   JZ             84373                          
  84301   CPTOPSP        -32, 4                         
  84309   CONST.O        0x00000000                     
  84315   ACTION         GetLocalInt                    
  84320   CPTOPSP        -32, 4                         
  84328   ACTION         StringToInt                    
  84333   NEQUAL.II                                     
  84335   JZ             84367                          
  84341   CONST.I        0                              
  84347   CPDOWNSP       -8, 4                          
  84355   MOVSP          -4                             
  84361   JMP            84367                          
  84367   JMP            87666                          
  84373   NOP                                           
  84375   CPTOPSP        -36, 4                         
  84383   CONST.S        "SE"                           
  84389   EQUAL.SS                                      
  84391   JZ             84464                          
  84397   CPTOPSP        -32, 4                         
  84405   CONST.O        0x00000000                     
  84411   ACTION         GetLocalString                 
  84416   CPTOPSP        -32, 4                         
  84424   EQUAL.SS                                      
  84426   JZ             84458                          
  84432   CONST.I        0                              
  84438   CPDOWNSP       -8, 4                          
  84446   MOVSP          -4                             
  84452   JMP            84458                          
  84458   JMP            87666                          
  84464   NOP                                           
  84466   CPTOPSP        -36, 4                         
  84474   CONST.S        "SN"                           
  84480   EQUAL.SS                                      
  84482   JZ             84555                          
  84488   CPTOPSP        -32, 4                         
  84496   CONST.O        0x00000000                     
  84502   ACTION         GetLocalString                 
  84507   CPTOPSP        -32, 4                         
  84515   NEQUAL.SS                                     
  84517   JZ             84549                          
  84523   CONST.I        0                              
  84529   CPDOWNSP       -8, 4                          
  84537   MOVSP          -4                             
  84543   JMP            84549                          
  84549   JMP            87666                          
  84555   NOP                                           
  84557   CPTOPSP        -36, 4                         
  84565   CONST.S        "HT"                           
  84571   EQUAL.SS                                      
  84573   JZ             84644                          
  84579   CPTOPSP        -32, 4                         
  84587   CONST.O        0x00000000                     
  84593   ACTION         GetItemPossessedBy             
  84598   CONST.O        0x00000001                     
  84604   NEQUAL.OO                                     
  84606   JZ             84638                          
  84612   CONST.I        0                              
  84618   CPDOWNSP       -8, 4                          
  84626   MOVSP          -4                             
  84632   JMP            84638                          
  84638   JMP            87666                          
  84644   NOP                                           
  84646   CPTOPSP        -36, 4                         
  84654   CONST.S        "HF"                           
  84660   EQUAL.SS                                      
  84662   JZ             84733                          
  84668   CPTOPSP        -32, 4                         
  84676   CONST.O        0x00000000                     
  84682   ACTION         GetItemPossessedBy             
  84687   CONST.O        0x00000001                     
  84693   EQUAL.OO                                      
  84695   JZ             84727                          
  84701   CONST.I        0                              
  84707   CPDOWNSP       -8, 4                          
  84715   MOVSP          -4                             
  84721   JMP            84727                          
  84727   JMP            87666                          
  84733   NOP                                           
  84735   CPTOPSP        -36, 4                         
  84743   CONST.S        "Se"                           
  84749   EQUAL.SS                                      
  84751   JZ             84835                          
  84757   CPTOPSP        -32, 4                         
  84765   CONST.O        0x00000000                     
  84771   ACTION         GetLocalString                 
  84776   CPTOPSP        -32, 4                         
  84784   CONST.O        0x00000000                     
  84790   ACTION         GetLocalString                 
  84795   EQUAL.SS                                      
  84797   JZ             84829                          
  84803   CONST.I        0                              
  84809   CPDOWNSP       -8, 4                          
  84817   MOVSP          -4                             
  84823   JMP            84829                          
  84829   JMP            87666                          
  84835   NOP                                           
  84837   CPTOPSP        -36, 4                         
  84845   CONST.S        "Sn"                           
  84851   EQUAL.SS                                      
  84853   JZ             84937                          
  84859   CPTOPSP        -32, 4                         
  84867   CONST.O        0x00000000                     
  84873   ACTION         GetLocalString                 
  84878   CPTOPSP        -32, 4                         
  84886   CONST.O        0x00000000                     
  84892   ACTION         GetLocalString                 
  84897   NEQUAL.SS                                     
  84899   JZ             84931                          
  84905   CONST.I        0                              
  84911   CPDOWNSP       -8, 4                          
  84919   MOVSP          -4                             
  84925   JMP            84931                          
  84931   JMP            87666                          
  84937   NOP                                           
  84939   CPTOPSP        -36, 4                         
  84947   CONST.S        "Ie"                           
  84953   EQUAL.SS                                      
  84955   JZ             85039                          
  84961   CPTOPSP        -32, 4                         
  84969   CONST.O        0x00000000                     
  84975   ACTION         GetLocalInt                    
  84980   CPTOPSP        -32, 4                         
  84988   CONST.O        0x00000000                     
  84994   ACTION         GetLocalInt                    
  84999   EQUAL.II                                      
  85001   JZ             85033                          
  85007   CONST.I        0                              
  85013   CPDOWNSP       -8, 4                          
  85021   MOVSP          -4                             
  85027   JMP            85033                          
  85033   JMP            87666                          
  85039   NOP                                           
  85041   CPTOPSP        -36, 4                         
  85049   CONST.S        "In"                           
  85055   EQUAL.SS                                      
  85057   JZ             85141                          
  85063   CPTOPSP        -32, 4                         
  85071   CONST.O        0x00000000                     
  85077   ACTION         GetLocalInt                    
  85082   CPTOPSP        -32, 4                         
  85090   CONST.O        0x00000000                     
  85096   ACTION         GetLocalInt                    
  85101   NEQUAL.II                                     
  85103   JZ             85135                          
  85109   CONST.I        0                              
  85115   CPDOWNSP       -8, 4                          
  85123   MOVSP          -4                             
  85129   JMP            85135                          
  85135   JMP            87666                          
  85141   NOP                                           
  85143   CPTOPSP        -36, 4                         
  85151   CONST.S        "Ig"                           
  85157   EQUAL.SS                                      
  85159   JZ             85243                          
  85165   CPTOPSP        -32, 4                         
  85173   CONST.O        0x00000000                     
  85179   ACTION         GetLocalInt                    
  85184   CPTOPSP        -32, 4                         
  85192   CONST.O        0x00000000                     
  85198   ACTION         GetLocalInt                    
  85203   GT.II                                         
  85205   JZ             85237                          
  85211   CONST.I        0                              
  85217   CPDOWNSP       -8, 4                          
  85225   MOVSP          -4                             
  85231   JMP            85237                          
  85237   JMP            87666                          
  85243   NOP                                           
  85245   CPTOPSP        -36, 4                         
  85253   CONST.S        "Il"                           
  85259   EQUAL.SS                                      
  85261   JZ             85345                          
  85267   CPTOPSP        -32, 4                         
  85275   CONST.O        0x00000000                     
  85281   ACTION         GetLocalInt                    
  85286   CPTOPSP        -32, 4                         
  85294   CONST.O        0x00000000                     
  85300   ACTION         GetLocalInt                    
  85305   LT.II                                         
  85307   JZ             85339                          
  85313   CONST.I        0                              
  85319   CPDOWNSP       -8, 4                          
  85327   MOVSP          -4                             
  85333   JMP            85339                          
  85339   JMP            87666                          
  85345   NOP                                           
  85347   CPTOPSP        -36, 4                         
  85355   CONST.S        "UA"                           
  85361   EQUAL.SS                                      
  85363   JZ             86283                          
  85369   CONST.O        0x00000000                     
  85375   ACTION         GetAlignmentGoodEvil           
  85380   CPDOWNSP       -24, 4                         
  85388   MOVSP          -4                             
  85394   CONST.O        0x00000000                     
  85400   ACTION         GetAlignmentLawChaos           
  85405   CPDOWNSP       -20, 4                         
  85413   MOVSP          -4                             
  85419   CONST.I        1                              
  85425   CPTOPSP        -36, 4                         
  85433   ACTION         GetStringLeft                  
  85438   CONST.S        "L"                            
  85443   EQUAL.SS                                      
  85445   JZ             85477                          
  85451   CONST.I        2                              
  85457   CPDOWNSP       -12, 4                         
  85465   MOVSP          -4                             
  85471   JMP            85653                          
  85477   NOP                                           
  85479   CONST.I        1                              
  85485   CPTOPSP        -36, 4                         
  85493   ACTION         GetStringLeft                  
  85498   CONST.S        "N"                            
  85503   EQUAL.SS                                      
  85505   CPTOPSP        -4, 4                          
  85513   JZ             85533                          
  85519   CPTOPSP        -4, 4                          
  85527   JMP            85559                          
  85533   CONST.I        1                              
  85539   CPTOPSP        -40, 4                         
  85547   ACTION         GetStringLeft                  
  85552   CONST.S        "T"                            
  85557   EQUAL.SS                                      
  85559   LOGOR.II                                      
  85561   JZ             85593                          
  85567   CONST.I        1                              
  85573   CPDOWNSP       -12, 4                         
  85581   MOVSP          -4                             
  85587   JMP            85653                          
  85593   NOP                                           
  85595   CONST.I        1                              
  85601   CPTOPSP        -36, 4                         
  85609   ACTION         GetStringLeft                  
  85614   CONST.S        "C"                            
  85619   EQUAL.SS                                      
  85621   JZ             85653                          
  85627   CONST.I        3                              
  85633   CPDOWNSP       -12, 4                         
  85641   MOVSP          -4                             
  85647   JMP            85653                          
  85653   CONST.I        1                              
  85659   CPTOPSP        -36, 4                         
  85667   ACTION         GetStringRight                 
  85672   CONST.S        "G"                            
  85677   EQUAL.SS                                      
  85679   JZ             85711                          
  85685   CONST.I        4                              
  85691   CPDOWNSP       -16, 4                         
  85699   MOVSP          -4                             
  85705   JMP            85831                          
  85711   NOP                                           
  85713   CONST.I        1                              
  85719   CPTOPSP        -36, 4                         
  85727   ACTION         GetStringRight                 
  85732   CONST.S        "N"                            
  85737   EQUAL.SS                                      
  85739   JZ             85771                          
  85745   CONST.I        1                              
  85751   CPDOWNSP       -16, 4                         
  85759   MOVSP          -4                             
  85765   JMP            85831                          
  85771   NOP                                           
  85773   CONST.I        1                              
  85779   CPTOPSP        -36, 4                         
  85787   ACTION         GetStringRight                 
  85792   CONST.S        "E"                            
  85797   EQUAL.SS                                      
  85799   JZ             85831                          
  85805   CONST.I        5                              
  85811   CPDOWNSP       -16, 4                         
  85819   MOVSP          -4                             
  85825   JMP            85831                          
  85831   CPTOPSP        -32, 4                         
  85839   CONST.S        "LAW"                          
  85846   EQUAL.SS                                      
  85848   JZ             85920                          
  85854   CONST.I        2                              
  85860   CPDOWNSP       -12, 4                         
  85868   MOVSP          -4                             
  85874   CONST.I        0                              
  85880   CPDOWNSP       -16, 4                         
  85888   MOVSP          -4                             
  85894   CONST.I        0                              
  85900   CPDOWNSP       -24, 4                         
  85908   MOVSP          -4                             
  85914   JMP            86193                          
  85920   NOP                                           
  85922   CPTOPSP        -32, 4                         
  85930   CONST.S        "CHA"                          
  85937   EQUAL.SS                                      
  85939   JZ             86011                          
  85945   CONST.I        3                              
  85951   CPDOWNSP       -12, 4                         
  85959   MOVSP          -4                             
  85965   CONST.I        0                              
  85971   CPDOWNSP       -16, 4                         
  85979   MOVSP          -4                             
  85985   CONST.I        0                              
  85991   CPDOWNSP       -24, 4                         
  85999   MOVSP          -4                             
  86005   JMP            86193                          
  86011   NOP                                           
  86013   CPTOPSP        -32, 4                         
  86021   CONST.S        "GOO"                          
  86028   EQUAL.SS                                      
  86030   JZ             86102                          
  86036   CONST.I        4                              
  86042   CPDOWNSP       -16, 4                         
  86050   MOVSP          -4                             
  86056   CONST.I        0                              
  86062   CPDOWNSP       -20, 4                         
  86070   MOVSP          -4                             
  86076   CONST.I        0                              
  86082   CPDOWNSP       -12, 4                         
  86090   MOVSP          -4                             
  86096   JMP            86193                          
  86102   NOP                                           
  86104   CPTOPSP        -32, 4                         
  86112   CONST.S        "EVI"                          
  86119   EQUAL.SS                                      
  86121   JZ             86193                          
  86127   CONST.I        5                              
  86133   CPDOWNSP       -16, 4                         
  86141   MOVSP          -4                             
  86147   CONST.I        0                              
  86153   CPDOWNSP       -20, 4                         
  86161   MOVSP          -4                             
  86167   CONST.I        0                              
  86173   CPDOWNSP       -12, 4                         
  86181   MOVSP          -4                             
  86187   JMP            86193                          
  86193   CPTOPSP        -20, 4                         
  86201   CPTOPSP        -16, 4                         
  86209   EQUAL.II                                      
  86211   CPTOPSP        -4, 4                          
  86219   JZ             86245                          
  86225   CPTOPSP        -20, 4                         
  86233   CPTOPSP        -16, 4                         
  86241   EQUAL.II                                      
  86243   LOGAND.II                                     
  86245   JZ             86277                          
  86251   CONST.I        0                              
  86257   CPDOWNSP       -8, 4                          
  86265   MOVSP          -4                             
  86271   JMP            86277                          
  86277   JMP            87666                          
  86283   NOP                                           
  86285   CPTOPSP        -36, 4                         
  86293   CONST.S        "UR"                           
  86299   EQUAL.SS                                      
  86301   JZ             86366                          
  86307   CONST.O        0x00000000                     
  86313   ACTION         GetResRef                      
  86318   CPTOPSP        -36, 4                         
  86326   EQUAL.SS                                      
  86328   JZ             86360                          
  86334   CONST.I        0                              
  86340   CPDOWNSP       -8, 4                          
  86348   MOVSP          -4                             
  86354   JMP            86360                          
  86360   JMP            87666                          
  86366   NOP                                           
  86368   CPTOPSP        -36, 4                         
  86376   CONST.S        "US"                           
  86382   EQUAL.SS                                      
  86384   JZ             86449                          
  86390   CONST.O        0x00000000                     
  86396   ACTION         GetTag                         
  86401   CPTOPSP        -36, 4                         
  86409   EQUAL.SS                                      
  86411   JZ             86443                          
  86417   CONST.I        0                              
  86423   CPDOWNSP       -8, 4                          
  86431   MOVSP          -4                             
  86437   JMP            86443                          
  86443   JMP            87666                          
  86449   NOP                                           
  86451   CPTOPSP        -36, 4                         
  86459   CONST.S        "UT"                           
  86465   EQUAL.SS                                      
  86467   JZ             86937                          
  86473   CPTOPSP        -32, 4                         
  86481   CONST.S        "d"                            
  86486   EQUAL.SS                                      
  86488   CPTOPSP        -4, 4                          
  86496   JZ             86516                          
  86502   CPTOPSP        -4, 4                          
  86510   JMP            86531                          
  86516   CPTOPSP        -36, 4                         
  86524   CONST.S        "D"                            
  86529   EQUAL.SS                                      
  86531   LOGOR.II                                      
  86533   CPTOPSP        -4, 4                          
  86541   JZ             86554                          
  86547   ACTION         GetIsDay                       
  86552   LOGAND.II                                     
  86554   JZ             86586                          
  86560   CONST.I        0                              
  86566   CPDOWNSP       -8, 4                          
  86574   MOVSP          -4                             
  86580   JMP            86931                          
  86586   NOP                                           
  86588   CPTOPSP        -32, 4                         
  86596   CONST.S        "n"                            
  86601   EQUAL.SS                                      
  86603   CPTOPSP        -4, 4                          
  86611   JZ             86631                          
  86617   CPTOPSP        -4, 4                          
  86625   JMP            86646                          
  86631   CPTOPSP        -36, 4                         
  86639   CONST.S        "N"                            
  86644   EQUAL.SS                                      
  86646   LOGOR.II                                      
  86648   CPTOPSP        -4, 4                          
  86656   JZ             86669                          
  86662   ACTION         GetIsNight                     
  86667   LOGAND.II                                     
  86669   JZ             86701                          
  86675   CONST.I        0                              
  86681   CPDOWNSP       -8, 4                          
  86689   MOVSP          -4                             
  86695   JMP            86931                          
  86701   NOP                                           
  86703   CPTOPSP        -32, 4                         
  86711   CONST.S        "u"                            
  86716   EQUAL.SS                                      
  86718   CPTOPSP        -4, 4                          
  86726   JZ             86746                          
  86732   CPTOPSP        -4, 4                          
  86740   JMP            86761                          
  86746   CPTOPSP        -36, 4                         
  86754   CONST.S        "U"                            
  86759   EQUAL.SS                                      
  86761   LOGOR.II                                      
  86763   CPTOPSP        -4, 4                          
  86771   JZ             86784                          
  86777   ACTION         GetIsDusk                      
  86782   LOGAND.II                                     
  86784   JZ             86816                          
  86790   CONST.I        0                              
  86796   CPDOWNSP       -8, 4                          
  86804   MOVSP          -4                             
  86810   JMP            86931                          
  86816   NOP                                           
  86818   CPTOPSP        -32, 4                         
  86826   CONST.S        "w"                            
  86831   EQUAL.SS                                      
  86833   CPTOPSP        -4, 4                          
  86841   JZ             86861                          
  86847   CPTOPSP        -4, 4                          
  86855   JMP            86876                          
  86861   CPTOPSP        -36, 4                         
  86869   CONST.S        "W"                            
  86874   EQUAL.SS                                      
  86876   LOGOR.II                                      
  86878   CPTOPSP        -4, 4                          
  86886   JZ             86899                          
  86892   ACTION         GetIsDawn                      
  86897   LOGAND.II                                     
  86899   JZ             86931                          
  86905   CONST.I        0                              
  86911   CPDOWNSP       -8, 4                          
  86919   MOVSP          -4                             
  86925   JMP            86931                          
  86931   JMP            87666                          
  86937   NOP                                           
  86939   CPTOPSP        -32, 4                         
  86947   CONST.S        "Uf"                           
  86953   EQUAL.SS                                      
  86955   JZ             87018                          
  86961   CONST.O        0x00000000                     
  86967   ACTION         GetGender                      
  86972   CONST.I        1                              
  86978   EQUAL.II                                      
  86980   JZ             87012                          
  86986   CONST.I        0                              
  86992   CPDOWNSP       -8, 4                          
  87000   MOVSP          -4                             
  87006   JMP            87012                          
  87012   JMP            87666                          
  87018   NOP                                           
  87020   CPTOPSP        -32, 4                         
  87028   CONST.S        "Um"                           
  87034   EQUAL.SS                                      
  87036   JZ             87099                          
  87042   CONST.O        0x00000000                     
  87048   ACTION         GetGender                      
  87053   CONST.I        0                              
  87059   EQUAL.II                                      
  87061   JZ             87093                          
  87067   CONST.I        0                              
  87073   CPDOWNSP       -8, 4                          
  87081   MOVSP          -4                             
  87087   JMP            87093                          
  87093   JMP            87666                          
  87099   NOP                                           
  87101   CPTOPSP        -32, 4                         
  87109   CONST.S        "UD"                           
  87115   EQUAL.SS                                      
  87117   JZ             87180                          
  87123   CONST.O        0x00000000                     
  87129   ACTION         GetRacialType                  
  87134   CONST.I        0                              
  87140   EQUAL.II                                      
  87142   JZ             87174                          
  87148   CONST.I        0                              
  87154   CPDOWNSP       -8, 4                          
  87162   MOVSP          -4                             
  87168   JMP            87174                          
  87174   JMP            87666                          
  87180   NOP                                           
  87182   CPTOPSP        -32, 4                         
  87190   CONST.S        "Ue"                           
  87196   EQUAL.SS                                      
  87198   JZ             87261                          
  87204   CONST.O        0x00000000                     
  87210   ACTION         GetRacialType                  
  87215   CONST.I        4                              
  87221   EQUAL.II                                      
  87223   JZ             87255                          
  87229   CONST.I        0                              
  87235   CPDOWNSP       -8, 4                          
  87243   MOVSP          -4                             
  87249   JMP            87255                          
  87255   JMP            87666                          
  87261   NOP                                           
  87263   CPTOPSP        -32, 4                         
  87271   CONST.S        "UE"                           
  87277   EQUAL.SS                                      
  87279   JZ             87342                          
  87285   CONST.O        0x00000000                     
  87291   ACTION         GetRacialType                  
  87296   CONST.I        1                              
  87302   EQUAL.II                                      
  87304   JZ             87336                          
  87310   CONST.I        0                              
  87316   CPDOWNSP       -8, 4                          
  87324   MOVSP          -4                             
  87330   JMP            87336                          
  87336   JMP            87666                          
  87342   NOP                                           
  87344   CPTOPSP        -32, 4                         
  87352   CONST.S        "UG"                           
  87358   EQUAL.SS                                      
  87360   JZ             87423                          
  87366   CONST.O        0x00000000                     
  87372   ACTION         GetRacialType                  
  87377   CONST.I        2                              
  87383   EQUAL.II                                      
  87385   JZ             87417                          
  87391   CONST.I        0                              
  87397   CPDOWNSP       -8, 4                          
  87405   MOVSP          -4                             
  87411   JMP            87417                          
  87417   JMP            87666                          
  87423   NOP                                           
  87425   CPTOPSP        -32, 4                         
  87433   CONST.S        "Uh"                           
  87439   EQUAL.SS                                      
  87441   JZ             87504                          
  87447   CONST.O        0x00000000                     
  87453   ACTION         GetRacialType                  
  87458   CONST.I        3                              
  87464   EQUAL.II                                      
  87466   JZ             87498                          
  87472   CONST.I        0                              
  87478   CPDOWNSP       -8, 4                          
  87486   MOVSP          -4                             
  87492   JMP            87498                          
  87498   JMP            87666                          
  87504   NOP                                           
  87506   CPTOPSP        -32, 4                         
  87514   CONST.S        "UH"                           
  87520   EQUAL.SS                                      
  87522   JZ             87585                          
  87528   CONST.O        0x00000000                     
  87534   ACTION         GetRacialType                  
  87539   CONST.I        6                              
  87545   EQUAL.II                                      
  87547   JZ             87579                          
  87553   CONST.I        0                              
  87559   CPDOWNSP       -8, 4                          
  87567   MOVSP          -4                             
  87573   JMP            87579                          
  87579   JMP            87666                          
  87585   NOP                                           
  87587   CPTOPSP        -32, 4                         
  87595   CONST.S        "UO"                           
  87601   EQUAL.SS                                      
  87603   JZ             87666                          
  87609   CONST.O        0x00000000                     
  87615   ACTION         GetRacialType                  
  87620   CONST.I        5                              
  87626   EQUAL.II                                      
  87628   JZ             87660                          
  87634   CONST.I        0                              
  87640   CPDOWNSP       -8, 4                          
  87648   MOVSP          -4                             
  87654   JMP            87660                          
  87660   JMP            87666                          
  87666   CPTOPSP        -4, 4                          
  87674   CONST.I        1                              
  87680   EQUAL.II                                      
  87682   JZ             87724                          
  87688   CONST.S        ""                             
  87692   CONST.S        "sGNBActions"                  
  87707   CONST.O        0x00000000                     
  87713   ACTION         SetLocalString                 
  87718   JMP            87724                          
  87724   CONST.I        0                              
  87730   JZ             87820                          
  87736   CONST.O        0x00000000                     
  87742   ACTION         GetTag                         
  87747   CONST.S        ":IF:"                         
  87755   ADD.SS                                        
  87757   CPTOPSP        -40, 4                         
  87765   ADD.SS                                        
  87767   CONST.S        "("                            
  87772   ADD.SS                                        
  87774   CPTOPSP        -36, 4                         
  87782   ADD.SS                                        
  87784   CONST.S        ","                            
  87789   ADD.SS                                        
  87791   CPTOPSP        -32, 4                         
  87799   ADD.SS                                        
  87801   CONST.S        ")"                            
  87806   ADD.SS                                        
  87808   JSR            21544                          
  87814   JMP            87820                          
  87820   MOVSP          -36                            
  87826   MOVSP          -4                             
  87832   RET                                           
  87834   RSADD.I                                       
  87836   CONST.I        0                              
  87842   CPDOWNSP       -8, 4                          
  87850   MOVSP          -4                             
  87856   CPTOPSP        -8, 4                          
  87864   CONST.S        "AID"                          
  87871   EQUAL.SS                                      
  87873   JZ             87905                          
  87879   CONST.I        1                              
  87885   CPDOWNSP       -8, 4                          
  87893   MOVSP          -4                             
  87899   JMP            94143                          
  87905   NOP                                           
  87907   CPTOPSP        -8, 4                          
  87915   CONST.S        "AURAOFVITALITY"               
  87933   EQUAL.SS                                      
  87935   JZ             87967                          
  87941   CONST.I        372                            
  87947   CPDOWNSP       -8, 4                          
  87955   MOVSP          -4                             
  87961   JMP            94143                          
  87967   NOP                                           
  87969   CPTOPSP        -8, 4                          
  87977   CONST.S        "BARKSKIN"                     
  87989   EQUAL.SS                                      
  87991   JZ             88023                          
  87997   CONST.I        3                              
  88003   CPDOWNSP       -8, 4                          
  88011   MOVSP          -4                             
  88017   JMP            94143                          
  88023   NOP                                           
  88025   CPTOPSP        -8, 4                          
  88033   CONST.S        "BLESS"                        
  88042   EQUAL.SS                                      
  88044   JZ             88076                          
  88050   CONST.I        6                              
  88056   CPDOWNSP       -8, 4                          
  88064   MOVSP          -4                             
  88070   JMP            94143                          
  88076   NOP                                           
  88078   CPTOPSP        -8, 4                          
  88086   CONST.S        "BULLSSTRENGTH"                
  88103   EQUAL.SS                                      
  88105   JZ             88137                          
  88111   CONST.I        9                              
  88117   CPDOWNSP       -8, 4                          
  88125   MOVSP          -4                             
  88131   JMP            94143                          
  88137   NOP                                           
  88139   CPTOPSP        -8, 4                          
  88147   CONST.S        "CATSGRACE"                    
  88160   EQUAL.SS                                      
  88162   JZ             88194                          
  88168   CONST.I        13                             
  88174   CPDOWNSP       -8, 4                          
  88182   MOVSP          -4                             
  88188   JMP            94143                          
  88194   NOP                                           
  88196   CPTOPSP        -8, 4                          
  88204   CONST.S        "CIRCLEOFDEATH"                
  88221   EQUAL.SS                                      
  88223   JZ             88255                          
  88229   CONST.I        18                             
  88235   CPDOWNSP       -8, 4                          
  88243   MOVSP          -4                             
  88249   JMP            94143                          
  88255   NOP                                           
  88257   CPTOPSP        -8, 4                          
  88265   CONST.S        "CIRCLEOFDOOM"                 
  88281   EQUAL.SS                                      
  88283   JZ             88315                          
  88289   CONST.I        19                             
  88295   CPDOWNSP       -8, 4                          
  88303   MOVSP          -4                             
  88309   JMP            94143                          
  88315   NOP                                           
  88317   CPTOPSP        -8, 4                          
  88325   CONST.S        "CLOAKOFCHAOS"                 
  88341   EQUAL.SS                                      
  88343   JZ             88375                          
  88349   CONST.I        22                             
  88355   CPDOWNSP       -8, 4                          
  88363   MOVSP          -4                             
  88369   JMP            94143                          
  88375   NOP                                           
  88377   CPTOPSP        -8, 4                          
  88385   CONST.S        "CLARITY"                      
  88396   EQUAL.SS                                      
  88398   JZ             88430                          
  88404   CONST.I        21                             
  88410   CPDOWNSP       -8, 4                          
  88418   MOVSP          -4                             
  88424   JMP            94143                          
  88430   NOP                                           
  88432   CPTOPSP        -8, 4                          
  88440   CONST.S        "CURECRITICALWO"..18           
  88462   EQUAL.SS                                      
  88464   JZ             88496                          
  88470   CONST.I        31                             
  88476   CPDOWNSP       -8, 4                          
  88484   MOVSP          -4                             
  88490   JMP            94143                          
  88496   NOP                                           
  88498   CPTOPSP        -8, 4                          
  88506   CONST.S        "CURELIGHTWOUND"               
  88525   EQUAL.SS                                      
  88527   JZ             88559                          
  88533   CONST.I        32                             
  88539   CPDOWNSP       -8, 4                          
  88547   MOVSP          -4                             
  88553   JMP            94143                          
  88559   NOP                                           
  88561   CPTOPSP        -8, 4                          
  88569   CONST.S        "CUREMINORWOUND"               
  88588   EQUAL.SS                                      
  88590   JZ             88622                          
  88596   CONST.I        33                             
  88602   CPDOWNSP       -8, 4                          
  88610   MOVSP          -4                             
  88616   JMP            94143                          
  88622   NOP                                           
  88624   CPTOPSP        -8, 4                          
  88632   CONST.S        "CUREMODERATEWO"..18           
  88654   EQUAL.SS                                      
  88656   JZ             88688                          
  88662   CONST.I        34                             
  88668   CPDOWNSP       -8, 4                          
  88676   MOVSP          -4                             
  88682   JMP            94143                          
  88688   NOP                                           
  88690   CPTOPSP        -8, 4                          
  88698   CONST.S        "CURESERIOUSWOU"..17           
  88719   EQUAL.SS                                      
  88721   JZ             88753                          
  88727   CONST.I        35                             
  88733   CPDOWNSP       -8, 4                          
  88741   MOVSP          -4                             
  88747   JMP            94143                          
  88753   NOP                                           
  88755   CPTOPSP        -8, 4                          
  88763   CONST.S        "DARKNESS"                     
  88775   EQUAL.SS                                      
  88777   JZ             88809                          
  88783   CONST.I        36                             
  88789   CPDOWNSP       -8, 4                          
  88797   MOVSP          -4                             
  88803   JMP            94143                          
  88809   NOP                                           
  88811   CPTOPSP        -8, 4                          
  88819   CONST.S        "DARKVISION"                   
  88833   EQUAL.SS                                      
  88835   JZ             88867                          
  88841   CONST.I        365                            
  88847   CPDOWNSP       -8, 4                          
  88855   MOVSP          -4                             
  88861   JMP            94143                          
  88867   NOP                                           
  88869   CPTOPSP        -8, 4                          
  88877   CONST.S        "DEATHWARD"                    
  88890   EQUAL.SS                                      
  88892   JZ             88924                          
  88898   CONST.I        38                             
  88904   CPDOWNSP       -8, 4                          
  88912   MOVSP          -4                             
  88918   JMP            94143                          
  88924   NOP                                           
  88926   CPTOPSP        -8, 4                          
  88934   CONST.S        "DIVINEPOWER"                  
  88949   EQUAL.SS                                      
  88951   JZ             88983                          
  88957   CONST.I        42                             
  88963   CPDOWNSP       -8, 4                          
  88971   MOVSP          -4                             
  88977   JMP            94143                          
  88983   NOP                                           
  88985   CPTOPSP        -8, 4                          
  88993   CONST.S        "EAGLESPLENDOR"                
  89010   EQUAL.SS                                      
  89012   JZ             89044                          
  89018   CONST.I        354                            
  89024   CPDOWNSP       -8, 4                          
  89032   MOVSP          -4                             
  89038   JMP            94143                          
  89044   NOP                                           
  89046   CPTOPSP        -8, 4                          
  89054   CONST.S        "ELEMENTALSHIEL"               
  89073   EQUAL.SS                                      
  89075   JZ             89107                          
  89081   CONST.I        47                             
  89087   CPDOWNSP       -8, 4                          
  89095   MOVSP          -4                             
  89101   JMP            94143                          
  89107   NOP                                           
  89109   CPTOPSP        -8, 4                          
  89117   CONST.S        "ENDURANCE"                    
  89130   EQUAL.SS                                      
  89132   JZ             89164                          
  89138   CONST.I        49                             
  89144   CPDOWNSP       -8, 4                          
  89152   MOVSP          -4                             
  89158   JMP            94143                          
  89164   NOP                                           
  89166   CPTOPSP        -8, 4                          
  89174   CONST.S        "ENDUREELEMENTS"               
  89192   EQUAL.SS                                      
  89194   JZ             89226                          
  89200   CONST.I        50                             
  89206   CPDOWNSP       -8, 4                          
  89214   MOVSP          -4                             
  89220   JMP            94143                          
  89226   NOP                                           
  89228   CPTOPSP        -8, 4                          
  89236   CONST.S        "ENERGYBUFFER"                 
  89252   EQUAL.SS                                      
  89254   JZ             89286                          
  89260   CONST.I        369                            
  89266   CPDOWNSP       -8, 4                          
  89274   MOVSP          -4                             
  89280   JMP            94143                          
  89286   NOP                                           
  89288   CPTOPSP        -8, 4                          
  89296   CONST.S        "ETHEREALVISAGE"               
  89314   EQUAL.SS                                      
  89316   JZ             89348                          
  89322   CONST.I        121                            
  89328   CPDOWNSP       -8, 4                          
  89336   MOVSP          -4                             
  89342   JMP            94143                          
  89348   NOP                                           
  89350   CPTOPSP        -8, 4                          
  89358   CONST.S        "FINDTRAPS"                    
  89371   EQUAL.SS                                      
  89373   JZ             89405                          
  89379   CONST.I        377                            
  89385   CPDOWNSP       -8, 4                          
  89393   MOVSP          -4                             
  89399   JMP            94143                          
  89405   NOP                                           
  89407   CPTOPSP        -8, 4                          
  89415   CONST.S        "FOXSCUNNING"                  
  89430   EQUAL.SS                                      
  89432   JZ             89464                          
  89438   CONST.I        356                            
  89444   CPDOWNSP       -8, 4                          
  89452   MOVSP          -4                             
  89458   JMP            94143                          
  89464   NOP                                           
  89466   CPTOPSP        -8, 4                          
  89474   CONST.S        "FREEDOMOFMOVEM"..17           
  89495   EQUAL.SS                                      
  89497   JZ             89529                          
  89503   CONST.I        62                             
  89509   CPDOWNSP       -8, 4                          
  89517   MOVSP          -4                             
  89523   JMP            94143                          
  89529   NOP                                           
  89531   CPTOPSP        -8, 4                          
  89539   CONST.S        "GATE"                         
  89547   EQUAL.SS                                      
  89549   JZ             89581                          
  89555   CONST.I        63                             
  89561   CPDOWNSP       -8, 4                          
  89569   MOVSP          -4                             
  89575   JMP            94143                          
  89581   NOP                                           
  89583   CPTOPSP        -8, 4                          
  89591   CONST.S        "GHOSTLYVISAGE"                
  89608   EQUAL.SS                                      
  89610   JZ             89642                          
  89616   CONST.I        120                            
  89622   CPDOWNSP       -8, 4                          
  89630   MOVSP          -4                             
  89636   JMP            94143                          
  89642   NOP                                           
  89644   CPTOPSP        -8, 4                          
  89652   CONST.S        "GLOBEOFINVULNE"..22           
  89678   EQUAL.SS                                      
  89680   JZ             89712                          
  89686   CONST.I        65                             
  89692   CPDOWNSP       -8, 4                          
  89700   MOVSP          -4                             
  89706   JMP            94143                          
  89712   NOP                                           
  89714   CPTOPSP        -8, 4                          
  89722   CONST.S        "GREATERBULLSST"..20           
  89746   EQUAL.SS                                      
  89748   JZ             89780                          
  89754   CONST.I        360                            
  89760   CPDOWNSP       -8, 4                          
  89768   MOVSP          -4                             
  89774   JMP            94143                          
  89780   NOP                                           
  89782   CPTOPSP        -8, 4                          
  89790   CONST.S        "GREATERCATSGRA"..16           
  89810   EQUAL.SS                                      
  89812   JZ             89844                          
  89818   CONST.I        361                            
  89824   CPDOWNSP       -8, 4                          
  89832   MOVSP          -4                             
  89838   JMP            94143                          
  89844   NOP                                           
  89846   CPTOPSP        -8, 4                          
  89854   CONST.S        "GREATEREAGLESP"..20           
  89878   EQUAL.SS                                      
  89880   JZ             89912                          
  89886   CONST.I        357                            
  89892   CPDOWNSP       -8, 4                          
  89900   MOVSP          -4                             
  89906   JMP            94143                          
  89912   NOP                                           
  89914   CPTOPSP        -8, 4                          
  89922   CONST.S        "GREATERENDURAN"..16           
  89942   EQUAL.SS                                      
  89944   JZ             89976                          
  89950   CONST.I        362                            
  89956   CPDOWNSP       -8, 4                          
  89964   MOVSP          -4                             
  89970   JMP            94143                          
  89976   NOP                                           
  89978   CPTOPSP        -8, 4                          
  89986   CONST.S        "GREATERFOXSCUN"..18           
  90008   EQUAL.SS                                      
  90010   JZ             90042                          
  90016   CONST.I        359                            
  90022   CPDOWNSP       -8, 4                          
  90030   MOVSP          -4                             
  90036   JMP            94143                          
  90042   NOP                                           
  90044   CPTOPSP        -8, 4                          
  90052   CONST.S        "GREATEROWLSWIS"..17           
  90073   EQUAL.SS                                      
  90075   JZ             90107                          
  90081   CONST.I        358                            
  90087   CPDOWNSP       -8, 4                          
  90095   MOVSP          -4                             
  90101   JMP            94143                          
  90107   NOP                                           
  90109   CPTOPSP        -8, 4                          
  90117   CONST.S        "GREATERRESTORA"..18           
  90139   EQUAL.SS                                      
  90141   JZ             90173                          
  90147   CONST.I        70                             
  90153   CPDOWNSP       -8, 4                          
  90161   MOVSP          -4                             
  90167   JMP            94143                          
  90173   NOP                                           
  90175   CPTOPSP        -8, 4                          
  90183   CONST.S        "GREATERSTONESK"..16           
  90203   EQUAL.SS                                      
  90205   JZ             90237                          
  90211   CONST.I        74                             
  90217   CPDOWNSP       -8, 4                          
  90225   MOVSP          -4                             
  90231   JMP            94143                          
  90237   NOP                                           
  90239   CPTOPSP        -8, 4                          
  90247   CONST.S        "HASTE"                        
  90256   EQUAL.SS                                      
  90258   JZ             90290                          
  90264   CONST.I        78                             
  90270   CPDOWNSP       -8, 4                          
  90278   MOVSP          -4                             
  90284   JMP            94143                          
  90290   NOP                                           
  90292   CPTOPSP        -8, 4                          
  90300   CONST.S        "HEAL"                         
  90308   EQUAL.SS                                      
  90310   JZ             90342                          
  90316   CONST.I        79                             
  90322   CPDOWNSP       -8, 4                          
  90330   MOVSP          -4                             
  90336   JMP            94143                          
  90342   NOP                                           
  90344   CPTOPSP        -8, 4                          
  90352   CONST.S        "HEALINGCIRCLE"                
  90369   EQUAL.SS                                      
  90371   JZ             90403                          
  90377   CONST.I        80                             
  90383   CPDOWNSP       -8, 4                          
  90391   MOVSP          -4                             
  90397   JMP            94143                          
  90403   NOP                                           
  90405   CPTOPSP        -8, 4                          
  90413   CONST.S        "HOLYAURA"                     
  90425   EQUAL.SS                                      
  90427   JZ             90459                          
  90433   CONST.I        84                             
  90439   CPDOWNSP       -8, 4                          
  90447   MOVSP          -4                             
  90453   JMP            94143                          
  90459   NOP                                           
  90461   CPTOPSP        -8, 4                          
  90469   CONST.S        "HOLYSWORD"                    
  90482   EQUAL.SS                                      
  90484   JZ             90516                          
  90490   CONST.I        538                            
  90496   CPDOWNSP       -8, 4                          
  90504   MOVSP          -4                             
  90510   JMP            94143                          
  90516   NOP                                           
  90518   CPTOPSP        -8, 4                          
  90526   CONST.S        "IDENTIFY"                     
  90538   EQUAL.SS                                      
  90540   JZ             90572                          
  90546   CONST.I        86                             
  90552   CPDOWNSP       -8, 4                          
  90560   MOVSP          -4                             
  90566   JMP            94143                          
  90572   NOP                                           
  90574   CPTOPSP        -8, 4                          
  90582   CONST.S        "IMPROVEDINVISI"..20           
  90606   EQUAL.SS                                      
  90608   JZ             90640                          
  90614   CONST.I        88                             
  90620   CPDOWNSP       -8, 4                          
  90628   MOVSP          -4                             
  90634   JMP            94143                          
  90640   NOP                                           
  90642   CPTOPSP        -8, 4                          
  90650   CONST.S        "INVISIBILITY"                 
  90666   EQUAL.SS                                      
  90668   JZ             90700                          
  90674   CONST.I        90                             
  90680   CPDOWNSP       -8, 4                          
  90688   MOVSP          -4                             
  90694   JMP            94143                          
  90700   NOP                                           
  90702   CPTOPSP        -8, 4                          
  90710   CONST.S        "INVISIBILITYSP"..18           
  90732   EQUAL.SS                                      
  90734   JZ             90766                          
  90740   CONST.I        92                             
  90746   CPDOWNSP       -8, 4                          
  90754   MOVSP          -4                             
  90760   JMP            94143                          
  90766   NOP                                           
  90768   CPTOPSP        -8, 4                          
  90776   CONST.S        "LEGENDLORE"                   
  90790   EQUAL.SS                                      
  90792   JZ             90824                          
  90798   CONST.I        376                            
  90804   CPDOWNSP       -8, 4                          
  90812   MOVSP          -4                             
  90818   JMP            94143                          
  90824   NOP                                           
  90826   CPTOPSP        -8, 4                          
  90834   CONST.S        "LIGHT"                        
  90843   EQUAL.SS                                      
  90845   JZ             90877                          
  90851   CONST.I        100                            
  90857   CPDOWNSP       -8, 4                          
  90865   MOVSP          -4                             
  90871   JMP            94143                          
  90877   NOP                                           
  90879   CPTOPSP        -8, 4                          
  90887   CONST.S        "MAGEARMOR"                    
  90900   EQUAL.SS                                      
  90902   JZ             90934                          
  90908   CONST.I        102                            
  90914   CPDOWNSP       -8, 4                          
  90922   MOVSP          -4                             
  90928   JMP            94143                          
  90934   NOP                                           
  90936   CPTOPSP        -8, 4                          
  90944   CONST.S        "MAGICCIRCLEAGA"..23           
  90971   EQUAL.SS                                      
  90973   JZ             91005                          
  90979   CONST.I        103                            
  90985   CPDOWNSP       -8, 4                          
  90993   MOVSP          -4                             
  90999   JMP            94143                          
  91005   NOP                                           
  91007   CPTOPSP        -8, 4                          
  91015   CONST.S        "MAGICCIRCLEAGA"..22           
  91041   EQUAL.SS                                      
  91043   JZ             91075                          
  91049   CONST.I        104                            
  91055   CPDOWNSP       -8, 4                          
  91063   MOVSP          -4                             
  91069   JMP            94143                          
  91075   NOP                                           
  91077   CPTOPSP        -8, 4                          
  91085   CONST.S        "MAGICCIRCLEAGA"..22           
  91111   EQUAL.SS                                      
  91113   JZ             91145                          
  91119   CONST.I        105                            
  91125   CPDOWNSP       -8, 4                          
  91133   MOVSP          -4                             
  91139   JMP            94143                          
  91145   NOP                                           
  91147   CPTOPSP        -8, 4                          
  91155   CONST.S        "MAGICCIRCLEAGA"..21           
  91180   EQUAL.SS                                      
  91182   JZ             91214                          
  91188   CONST.I        106                            
  91194   CPDOWNSP       -8, 4                          
  91202   MOVSP          -4                             
  91208   JMP            94143                          
  91214   NOP                                           
  91216   CPTOPSP        -8, 4                          
  91224   CONST.S        "MAGICVESTMENT"                
  91241   EQUAL.SS                                      
  91243   JZ             91275                          
  91249   CONST.I        546                            
  91255   CPDOWNSP       -8, 4                          
  91263   MOVSP          -4                             
  91269   JMP            94143                          
  91275   NOP                                           
  91277   CPTOPSP        -8, 4                          
  91285   CONST.S        "MASSHEAL"                     
  91297   EQUAL.SS                                      
  91299   JZ             91331                          
  91305   CONST.I        114                            
  91311   CPDOWNSP       -8, 4                          
  91319   MOVSP          -4                             
  91325   JMP            94143                          
  91331   NOP                                           
  91333   CPTOPSP        -8, 4                          
  91341   CONST.S        "MINORGLOBEOFIN"..27           
  91372   EQUAL.SS                                      
  91374   JZ             91406                          
  91380   CONST.I        119                            
  91386   CPDOWNSP       -8, 4                          
  91394   MOVSP          -4                             
  91400   JMP            94143                          
  91406   NOP                                           
  91408   CPTOPSP        -8, 4                          
  91416   CONST.S        "MORDENKAINENSS"..18           
  91438   EQUAL.SS                                      
  91440   JZ             91472                          
  91446   CONST.I        123                            
  91452   CPDOWNSP       -8, 4                          
  91460   MOVSP          -4                             
  91466   JMP            94143                          
  91472   NOP                                           
  91474   CPTOPSP        -8, 4                          
  91482   CONST.S        "NEGATIVEENERGY"..24           
  91510   EQUAL.SS                                      
  91512   JZ             91544                          
  91518   CONST.I        125                            
  91524   CPDOWNSP       -8, 4                          
  91532   MOVSP          -4                             
  91538   JMP            94143                          
  91544   NOP                                           
  91546   CPTOPSP        -8, 4                          
  91554   CONST.S        "NEUTRALIZEPOIS"..16           
  91574   EQUAL.SS                                      
  91576   JZ             91608                          
  91582   CONST.I        126                            
  91588   CPDOWNSP       -8, 4                          
  91596   MOVSP          -4                             
  91602   JMP            94143                          
  91608   NOP                                           
  91610   CPTOPSP        -8, 4                          
  91618   CONST.S        "OWLSWISDOM"                   
  91632   EQUAL.SS                                      
  91634   JZ             91666                          
  91640   CONST.I        355                            
  91646   CPDOWNSP       -8, 4                          
  91654   MOVSP          -4                             
  91660   JMP            94143                          
  91666   NOP                                           
  91668   CPTOPSP        -8, 4                          
  91676   CONST.S        "PRAYER"                       
  91686   EQUAL.SS                                      
  91688   JZ             91720                          
  91694   CONST.I        133                            
  91700   CPDOWNSP       -8, 4                          
  91708   MOVSP          -4                             
  91714   JMP            94143                          
  91720   NOP                                           
  91722   CPTOPSP        -8, 4                          
  91730   CONST.S        "PREMONITION"                  
  91745   EQUAL.SS                                      
  91747   JZ             91779                          
  91753   CONST.I        134                            
  91759   CPDOWNSP       -8, 4                          
  91767   MOVSP          -4                             
  91773   JMP            94143                          
  91779   NOP                                           
  91781   CPTOPSP        -8, 4                          
  91789   CONST.S        "PROTECTIONFROM"..19           
  91812   EQUAL.SS                                      
  91814   JZ             91846                          
  91820   CONST.I        136                            
  91826   CPDOWNSP       -8, 4                          
  91834   MOVSP          -4                             
  91840   JMP            94143                          
  91846   NOP                                           
  91848   CPTOPSP        -8, 4                          
  91856   CONST.S        "PROTECTIONFROM"..22           
  91882   EQUAL.SS                                      
  91884   JZ             91916                          
  91890   CONST.I        137                            
  91896   CPDOWNSP       -8, 4                          
  91904   MOVSP          -4                             
  91910   JMP            94143                          
  91916   NOP                                           
  91918   CPTOPSP        -8, 4                          
  91926   CONST.S        "PROTECTIONFROM"..18           
  91948   EQUAL.SS                                      
  91950   JZ             91982                          
  91956   CONST.I        138                            
  91962   CPDOWNSP       -8, 4                          
  91970   MOVSP          -4                             
  91976   JMP            94143                          
  91982   NOP                                           
  91984   CPTOPSP        -8, 4                          
  91992   CONST.S        "PROTECTIONFROM"..18           
  92014   EQUAL.SS                                      
  92016   JZ             92048                          
  92022   CONST.I        139                            
  92028   CPDOWNSP       -8, 4                          
  92036   MOVSP          -4                             
  92042   JMP            94143                          
  92048   NOP                                           
  92050   CPTOPSP        -8, 4                          
  92058   CONST.S        "PROTECTIONFROM"..17           
  92079   EQUAL.SS                                      
  92081   JZ             92113                          
  92087   CONST.I        140                            
  92093   CPDOWNSP       -8, 4                          
  92101   MOVSP          -4                             
  92107   JMP            94143                          
  92113   NOP                                           
  92115   CPTOPSP        -8, 4                          
  92123   CONST.S        "PROTECTIONFROM"..20           
  92147   EQUAL.SS                                      
  92149   JZ             92181                          
  92155   CONST.I        141                            
  92161   CPDOWNSP       -8, 4                          
  92169   MOVSP          -4                             
  92175   JMP            94143                          
  92181   NOP                                           
  92183   CPTOPSP        -8, 4                          
  92191   CONST.S        "REGENERATE"                   
  92205   EQUAL.SS                                      
  92207   JZ             92239                          
  92213   CONST.I        374                            
  92219   CPDOWNSP       -8, 4                          
  92227   MOVSP          -4                             
  92233   JMP            94143                          
  92239   NOP                                           
  92241   CPTOPSP        -8, 4                          
  92249   CONST.S        "REMOVEBLINDNES"..26           
  92279   EQUAL.SS                                      
  92281   JZ             92313                          
  92287   CONST.I        145                            
  92293   CPDOWNSP       -8, 4                          
  92301   MOVSP          -4                             
  92307   JMP            94143                          
  92313   NOP                                           
  92315   CPTOPSP        -8, 4                          
  92323   CONST.S        "REMOVECURSE"                  
  92338   EQUAL.SS                                      
  92340   JZ             92372                          
  92346   CONST.I        146                            
  92352   CPDOWNSP       -8, 4                          
  92360   MOVSP          -4                             
  92366   JMP            94143                          
  92372   NOP                                           
  92374   CPTOPSP        -8, 4                          
  92382   CONST.S        "REMOVEDISEASE"                
  92399   EQUAL.SS                                      
  92401   JZ             92433                          
  92407   CONST.I        147                            
  92413   CPDOWNSP       -8, 4                          
  92421   MOVSP          -4                             
  92427   JMP            94143                          
  92433   NOP                                           
  92435   CPTOPSP        -8, 4                          
  92443   CONST.S        "REMOVEFEAR"                   
  92457   EQUAL.SS                                      
  92459   JZ             92491                          
  92465   CONST.I        148                            
  92471   CPDOWNSP       -8, 4                          
  92479   MOVSP          -4                             
  92485   JMP            94143                          
  92491   NOP                                           
  92493   CPTOPSP        -8, 4                          
  92501   CONST.S        "REMOVEPARALYSI"               
  92520   EQUAL.SS                                      
  92522   JZ             92554                          
  92528   CONST.I        149                            
  92534   CPDOWNSP       -8, 4                          
  92542   MOVSP          -4                             
  92548   JMP            94143                          
  92554   NOP                                           
  92556   CPTOPSP        -8, 4                          
  92564   CONST.S        "RESISTELEMENTS"               
  92582   EQUAL.SS                                      
  92584   JZ             92616                          
  92590   CONST.I        150                            
  92596   CPDOWNSP       -8, 4                          
  92604   MOVSP          -4                             
  92610   JMP            94143                          
  92616   NOP                                           
  92618   CPTOPSP        -8, 4                          
  92626   CONST.S        "RESISTANCE"                   
  92640   EQUAL.SS                                      
  92642   JZ             92674                          
  92648   CONST.I        151                            
  92654   CPDOWNSP       -8, 4                          
  92662   MOVSP          -4                             
  92668   JMP            94143                          
  92674   NOP                                           
  92676   CPTOPSP        -8, 4                          
  92684   CONST.S        "RESTORATION"                  
  92699   EQUAL.SS                                      
  92701   JZ             92733                          
  92707   CONST.I        152                            
  92713   CPDOWNSP       -8, 4                          
  92721   MOVSP          -4                             
  92727   JMP            94143                          
  92733   NOP                                           
  92735   CPTOPSP        -8, 4                          
  92743   CONST.S        "SANCTUARY"                    
  92756   EQUAL.SS                                      
  92758   JZ             92790                          
  92764   CONST.I        154                            
  92770   CPDOWNSP       -8, 4                          
  92778   MOVSP          -4                             
  92784   JMP            94143                          
  92790   NOP                                           
  92792   CPTOPSP        -8, 4                          
  92800   CONST.S        "SEEINVISIBILIT"               
  92819   EQUAL.SS                                      
  92821   JZ             92853                          
  92827   CONST.I        157                            
  92833   CPDOWNSP       -8, 4                          
  92841   MOVSP          -4                             
  92847   JMP            94143                          
  92853   NOP                                           
  92855   CPTOPSP        -8, 4                          
  92863   CONST.S        "SHAPECHANGE"                  
  92878   EQUAL.SS                                      
  92880   JZ             92912                          
  92886   CONST.I        161                            
  92892   CPDOWNSP       -8, 4                          
  92900   MOVSP          -4                             
  92906   JMP            94143                          
  92912   NOP                                           
  92914   CPTOPSP        -8, 4                          
  92922   CONST.S        "SHIELDOFLAW"                  
  92937   EQUAL.SS                                      
  92939   JZ             92971                          
  92945   CONST.I        162                            
  92951   CPDOWNSP       -8, 4                          
  92959   MOVSP          -4                             
  92965   JMP            94143                          
  92971   NOP                                           
  92973   CPTOPSP        -8, 4                          
  92981   CONST.S        "SPELLMANTLE"                  
  92996   EQUAL.SS                                      
  92998   JZ             93030                          
  93004   CONST.I        169                            
  93010   CPDOWNSP       -8, 4                          
  93018   MOVSP          -4                             
  93024   JMP            94143                          
  93030   NOP                                           
  93032   CPTOPSP        -8, 4                          
  93040   CONST.S        "SPELLRESISTANC"               
  93059   EQUAL.SS                                      
  93061   JZ             93093                          
  93067   CONST.I        168                            
  93073   CPDOWNSP       -8, 4                          
  93081   MOVSP          -4                             
  93087   JMP            94143                          
  93093   NOP                                           
  93095   CPTOPSP        -8, 4                          
  93103   CONST.S        "SPHEREOFCHAOS"                
  93120   EQUAL.SS                                      
  93122   JZ             93154                          
  93128   CONST.I        170                            
  93134   CPDOWNSP       -8, 4                          
  93142   MOVSP          -4                             
  93148   JMP            94143                          
  93154   NOP                                           
  93156   CPTOPSP        -8, 4                          
  93164   CONST.S        "STONESKIN"                    
  93177   EQUAL.SS                                      
  93179   JZ             93211                          
  93185   CONST.I        172                            
  93191   CPDOWNSP       -8, 4                          
  93199   MOVSP          -4                             
  93205   JMP            94143                          
  93211   NOP                                           
  93213   CPTOPSP        -8, 4                          
  93221   CONST.S        "SUMMONCREATURE"               
  93240   EQUAL.SS                                      
  93242   JZ             93274                          
  93248   CONST.I        174                            
  93254   CPDOWNSP       -8, 4                          
  93262   MOVSP          -4                             
  93268   JMP            94143                          
  93274   NOP                                           
  93276   CPTOPSP        -8, 4                          
  93284   CONST.S        "SUMMONCREATURE"..16           
  93304   EQUAL.SS                                      
  93306   JZ             93338                          
  93312   CONST.I        175                            
  93318   CPDOWNSP       -8, 4                          
  93326   MOVSP          -4                             
  93332   JMP            94143                          
  93338   NOP                                           
  93340   CPTOPSP        -8, 4                          
  93348   CONST.S        "SUMMONCREATURE"..17           
  93369   EQUAL.SS                                      
  93371   JZ             93403                          
  93377   CONST.I        176                            
  93383   CPDOWNSP       -8, 4                          
  93391   MOVSP          -4                             
  93397   JMP            94143                          
  93403   NOP                                           
  93405   CPTOPSP        -8, 4                          
  93413   CONST.S        "SUMMONCREATURE"..16           
  93433   EQUAL.SS                                      
  93435   JZ             93467                          
  93441   CONST.I        177                            
  93447   CPDOWNSP       -8, 4                          
  93455   MOVSP          -4                             
  93461   JMP            94143                          
  93467   NOP                                           
  93469   CPTOPSP        -8, 4                          
  93477   CONST.S        "SUMMONCREATURE"               
  93496   EQUAL.SS                                      
  93498   JZ             93530                          
  93504   CONST.I        179                            
  93510   CPDOWNSP       -8, 4                          
  93518   MOVSP          -4                             
  93524   JMP            94143                          
  93530   NOP                                           
  93532   CPTOPSP        -8, 4                          
  93540   CONST.S        "SUMMONCREATURE"..16           
  93560   EQUAL.SS                                      
  93562   JZ             93594                          
  93568   CONST.I        180                            
  93574   CPDOWNSP       -8, 4                          
  93582   MOVSP          -4                             
  93588   JMP            94143                          
  93594   NOP                                           
  93596   CPTOPSP        -8, 4                          
  93604   CONST.S        "SUMMONCREATURE"..17           
  93625   EQUAL.SS                                      
  93627   JZ             93659                          
  93633   CONST.I        181                            
  93639   CPDOWNSP       -8, 4                          
  93647   MOVSP          -4                             
  93653   JMP            94143                          
  93659   NOP                                           
  93661   CPTOPSP        -8, 4                          
  93669   CONST.S        "SUMMONCREATURE"..18           
  93691   EQUAL.SS                                      
  93693   JZ             93725                          
  93699   CONST.I        182                            
  93705   CPDOWNSP       -8, 4                          
  93713   MOVSP          -4                             
  93719   JMP            94143                          
  93725   NOP                                           
  93727   CPTOPSP        -8, 4                          
  93735   CONST.S        "SUMMONCREATURE"..16           
  93755   EQUAL.SS                                      
  93757   JZ             93789                          
  93763   CONST.I        178                            
  93769   CPDOWNSP       -8, 4                          
  93777   MOVSP          -4                             
  93783   JMP            94143                          
  93789   NOP                                           
  93791   CPTOPSP        -8, 4                          
  93799   CONST.S        "TENSERSTRANSFO"..21           
  93824   EQUAL.SS                                      
  93826   JZ             93858                          
  93832   CONST.I        184                            
  93838   CPDOWNSP       -8, 4                          
  93846   MOVSP          -4                             
  93852   JMP            94143                          
  93858   NOP                                           
  93860   CPTOPSP        -8, 4                          
  93868   CONST.S        "TIMESTOP"                     
  93880   EQUAL.SS                                      
  93882   JZ             93914                          
  93888   CONST.I        185                            
  93894   CPDOWNSP       -8, 4                          
  93902   MOVSP          -4                             
  93908   JMP            94143                          
  93914   NOP                                           
  93916   CPTOPSP        -8, 4                          
  93924   CONST.S        "TRUESEEING"                   
  93938   EQUAL.SS                                      
  93940   JZ             93972                          
  93946   CONST.I        186                            
  93952   CPDOWNSP       -8, 4                          
  93960   MOVSP          -4                             
  93966   JMP            94143                          
  93972   NOP                                           
  93974   CPTOPSP        -8, 4                          
  93982   CONST.S        "UNHOLYAURA"                   
  93996   EQUAL.SS                                      
  93998   JZ             94030                          
  94004   CONST.I        187                            
  94010   CPDOWNSP       -8, 4                          
  94018   MOVSP          -4                             
  94024   JMP            94143                          
  94030   NOP                                           
  94032   CPTOPSP        -8, 4                          
  94040   CONST.S        "VIRTUE"                       
  94050   EQUAL.SS                                      
  94052   JZ             94084                          
  94058   CONST.I        189                            
  94064   CPDOWNSP       -8, 4                          
  94072   MOVSP          -4                             
  94078   JMP            94143                          
  94084   NOP                                           
  94086   CPTOPSP        -8, 4                          
  94094   CONST.S        "WORDOFFAITH"                  
  94109   EQUAL.SS                                      
  94111   JZ             94143                          
  94117   CONST.I        194                            
  94123   CPDOWNSP       -8, 4                          
  94131   MOVSP          -4                             
  94137   JMP            94143                          
  94143   CONST.I        0                              
  94149   JZ             94214                          
  94155   CONST.O        0x00000000                     
  94161   ACTION         GetTag                         
  94166   CONST.S        "  CAST SPELL ="..20           
  94190   ADD.SS                                        
  94192   CPTOPSP        -12, 4                         
  94200   ADD.SS                                        
  94202   JSR            21544                          
  94208   JMP            94214                          
  94214   CPTOPSP        -4, 4                          
  94222   CONST.I        0                              
  94228   NEQUAL.II                                     
  94230   JZ             94390                          
  94236   CONST.I        0                              
  94242   JZ             94283                          
  94248   CONST.S        "     SPELL IS "..19           
  94271   JSR            21544                          
  94277   JMP            94283                          
  94283   CONST.I        0                              
  94289   JZ             94335                          
  94295   CONST.S        "     HAS SPELL"..24           
  94323   JSR            21544                          
  94329   JMP            94335                          
  94335   CONST.I        0                              
  94341   CONST.I        0                              
  94347   CONST.I        0                              
  94353   CONST.I        0                              
  94359   CONST.I        255                            
  94365   CONST.O        0x00000000                     
  94371   CPTOPSP        -28, 4                         
  94379   ACTION         ActionCastSpellAtObject        
  94384   JMP            94390                          
  94390   MOVSP          -4                             
  94396   MOVSP          -4                             
  94402   RET                                           
  94404   RSADD.S                                       
  94406   CPTOPSP        -8, 4                          
  94414   ACTION         GetStringLength                
  94419   CONST.I        2                              
  94425   SUB.II                                        
  94427   CPTOPSP        -12, 4                         
  94435   ACTION         GetStringRight                 
  94440   CPDOWNSP       -8, 4                          
  94448   MOVSP          -4                             
  94454   CPTOPSP        -4, 4                          
  94462   ACTION         GetStringLength                
  94467   CONST.I        2                              
  94473   GT.II                                         
  94475   JZ             94870                          
  94481   RSADD.O                                       
  94483   CONST.O        0x00000000                     
  94489   CONST.I        1                              
  94495   ACTION         GetItemInSlot                  
  94500   CPDOWNSP       -8, 4                          
  94508   MOVSP          -4                             
  94514   CPTOPSP        -8, 4                          
  94522   CONST.S        "NONE"                         
  94530   NEQUAL.SS                                     
  94532   CPTOPSP        -4, 4                          
  94540   JZ             94571                          
  94546   CPTOPSP        -8, 4                          
  94554   ACTION         GetResRef                      
  94559   CPTOPSP        -16, 4                         
  94567   NEQUAL.SS                                     
  94569   LOGAND.II                                     
  94571   JZ             94784                          
  94577   RSADD.O                                       
  94579   CPTOPSP        -12, 4                         
  94587   CONST.O        0x00000000                     
  94593   ACTION         GetItemPossessedBy             
  94598   CPDOWNSP       -8, 4                          
  94606   MOVSP          -4                             
  94612   CPTOPSP        -4, 4                          
  94620   CONST.O        0x00000001                     
  94626   EQUAL.OO                                      
  94628   JZ             94683                          
  94634   CONST.S        ""                             
  94638   CONST.I        1                              
  94644   CONST.O        0x00000000                     
  94650   CPTOPSP        -24, 4                         
  94658   ACTION         CreateItemOnObject             
  94663   CPDOWNSP       -8, 4                          
  94671   MOVSP          -4                             
  94677   JMP            94683                          
  94683   CPTOPSP        -4, 4                          
  94691   CONST.O        0x00000001                     
  94697   NEQUAL.OO                                     
  94699   JZ             94772                          
  94705   CONST.I        1                              
  94711   CPTOPSP        -8, 4                          
  94719   ACTION         ActionEquipItem                
  94724   STORESTATE.E0  60, 16                         
  94734   JMP            94761                          
  94740   CONST.F        0                              
  94746   CPTOPSP        -12, 4                         
  94754   ACTION         DestroyObject                  
  94759   RET                                           
  94761   ACTION         ActionDoCommand                
  94766   JMP            94772                          
  94772   MOVSP          -4                             
  94778   JMP            94858                          
  94784   NOP                                           
  94786   CPTOPSP        -8, 4                          
  94794   CONST.S        "NONE"                         
  94802   EQUAL.SS                                      
  94804   JZ             94858                          
  94810   STORESTATE.E0  60, 12                         
  94820   JMP            94847                          
  94826   CONST.F        0                              
  94832   CPTOPSP        -8, 4                          
  94840   ACTION         DestroyObject                  
  94845   RET                                           
  94847   ACTION         ActionDoCommand                
  94852   JMP            94858                          
  94858   MOVSP          -4                             
  94864   JMP            94870                          
  94870   MOVSP          -4                             
  94876   MOVSP          -4                             
  94882   RET                                           
  94884   RSADD.S                                       
  94886   CONST.S        ""                             
  94890   CPDOWNSP       -8, 4                          
  94898   MOVSP          -4                             
  94904   RSADD.I                                       
  94906   CONST.I        0                              
  94912   CPDOWNSP       -8, 4                          
  94920   MOVSP          -4                             
  94926   CONST.I        4                              
  94932   CPTOPSP        -16, 4                         
  94940   ACTION         GetStringLeft                  
  94945   CONST.S        "POLY"                         
  94953   EQUAL.SS                                      
  94955   JZ             95015                          
  94961   CPTOPSP        -12, 4                         
  94969   ACTION         GetStringLength                
  94974   CONST.I        4                              
  94980   SUB.II                                        
  94982   CPTOPSP        -16, 4                         
  94990   ACTION         GetStringRight                 
  94995   CPDOWNSP       -12, 4                         
  95003   MOVSP          -4                             
  95009   JMP            95015                          
  95015   CONST.I        2                              
  95021   CPTOPSP        -16, 4                         
  95029   ACTION         GetStringLeft                  
  95034   CONST.S        "PY"                           
  95040   EQUAL.SS                                      
  95042   JZ             95102                          
  95048   CPTOPSP        -12, 4                         
  95056   ACTION         GetStringLength                
  95061   CONST.I        2                              
  95067   SUB.II                                        
  95069   CPTOPSP        -16, 4                         
  95077   ACTION         GetStringRight                 
  95082   CPDOWNSP       -12, 4                         
  95090   MOVSP          -4                             
  95096   JMP            95102                          
  95102   CPTOPSP        -8, 4                          
  95110   ACTION         StringToInt                    
  95115   CPDOWNSP       -8, 4                          
  95123   MOVSP          -4                             
  95129   RSADD.I                                       
  95131   CONST.I        25                             
  95137   CPDOWNSP       -8, 4                          
  95145   MOVSP          -4                             
  95151   CPTOPSP        -8, 4                          
  95159   CONST.I        1                              
  95165   EQUAL.II                                      
  95167   JZ             95199                          
  95173   CONST.I        10                             
  95179   CPDOWNSP       -8, 4                          
  95187   MOVSP          -4                             
  95193   JMP            96999                          
  95199   NOP                                           
  95201   CPTOPSP        -8, 4                          
  95209   CONST.I        2                              
  95215   EQUAL.II                                      
  95217   JZ             95249                          
  95223   CONST.I        24                             
  95229   CPDOWNSP       -8, 4                          
  95237   MOVSP          -4                             
  95243   JMP            96999                          
  95249   NOP                                           
  95251   CPTOPSP        -8, 4                          
  95259   CONST.I        3                              
  95265   EQUAL.II                                      
  95267   JZ             95299                          
  95273   CONST.I        21                             
  95279   CPDOWNSP       -8, 4                          
  95287   MOVSP          -4                             
  95293   JMP            96999                          
  95299   NOP                                           
  95301   CPTOPSP        -8, 4                          
  95309   CONST.I        4                              
  95315   EQUAL.II                                      
  95317   JZ             95349                          
  95323   CONST.I        27                             
  95329   CPDOWNSP       -8, 4                          
  95337   MOVSP          -4                             
  95343   JMP            96999                          
  95349   NOP                                           
  95351   CPTOPSP        -8, 4                          
  95359   CONST.I        5                              
  95365   EQUAL.II                                      
  95367   JZ             95399                          
  95373   CONST.I        11                             
  95379   CPDOWNSP       -8, 4                          
  95387   MOVSP          -4                             
  95393   JMP            96999                          
  95399   NOP                                           
  95401   CPTOPSP        -8, 4                          
  95409   CONST.I        6                              
  95415   EQUAL.II                                      
  95417   JZ             95449                          
  95423   CONST.I        37                             
  95429   CPDOWNSP       -8, 4                          
  95437   MOVSP          -4                             
  95443   JMP            96999                          
  95449   NOP                                           
  95451   CPTOPSP        -8, 4                          
  95459   CONST.I        7                              
  95465   EQUAL.II                                      
  95467   JZ             95499                          
  95473   CONST.I        36                             
  95479   CPDOWNSP       -8, 4                          
  95487   MOVSP          -4                             
  95493   JMP            96999                          
  95499   NOP                                           
  95501   CPTOPSP        -8, 4                          
  95509   CONST.I        8                              
  95515   EQUAL.II                                      
  95517   JZ             95549                          
  95523   CONST.I        33                             
  95529   CPDOWNSP       -8, 4                          
  95537   MOVSP          -4                             
  95543   JMP            96999                          
  95549   NOP                                           
  95551   CPTOPSP        -8, 4                          
  95559   CONST.I        9                              
  95565   EQUAL.II                                      
  95567   JZ             95599                          
  95573   CONST.I        34                             
  95579   CPDOWNSP       -8, 4                          
  95587   MOVSP          -4                             
  95593   JMP            96999                          
  95599   NOP                                           
  95601   CPTOPSP        -8, 4                          
  95609   CONST.I        10                             
  95615   EQUAL.II                                      
  95617   JZ             95649                          
  95623   CONST.I        35                             
  95629   CPDOWNSP       -8, 4                          
  95637   MOVSP          -4                             
  95643   JMP            96999                          
  95649   NOP                                           
  95651   CPTOPSP        -8, 4                          
  95659   CONST.I        11                             
  95665   EQUAL.II                                      
  95667   JZ             95699                          
  95673   CONST.I        28                             
  95679   CPDOWNSP       -8, 4                          
  95687   MOVSP          -4                             
  95693   JMP            96999                          
  95699   NOP                                           
  95701   CPTOPSP        -8, 4                          
  95709   CONST.I        12                             
  95715   EQUAL.II                                      
  95717   JZ             95749                          
  95723   CONST.I        20                             
  95729   CPDOWNSP       -8, 4                          
  95737   MOVSP          -4                             
  95743   JMP            96999                          
  95749   NOP                                           
  95751   CPTOPSP        -8, 4                          
  95759   CONST.I        13                             
  95765   EQUAL.II                                      
  95767   JZ             95799                          
  95773   CONST.I        19                             
  95779   CPDOWNSP       -8, 4                          
  95787   MOVSP          -4                             
  95793   JMP            96999                          
  95799   NOP                                           
  95801   CPTOPSP        -8, 4                          
  95809   CONST.I        14                             
  95815   EQUAL.II                                      
  95817   JZ             95849                          
  95823   CONST.I        17                             
  95829   CPDOWNSP       -8, 4                          
  95837   MOVSP          -4                             
  95843   JMP            96999                          
  95849   NOP                                           
  95851   CPTOPSP        -8, 4                          
  95859   CONST.I        15                             
  95865   EQUAL.II                                      
  95867   JZ             95899                          
  95873   CONST.I        18                             
  95879   CPDOWNSP       -8, 4                          
  95887   MOVSP          -4                             
  95893   JMP            96999                          
  95899   NOP                                           
  95901   CPTOPSP        -8, 4                          
  95909   CONST.I        16                             
  95915   EQUAL.II                                      
  95917   JZ             95949                          
  95923   CONST.I        9                              
  95929   CPDOWNSP       -8, 4                          
  95937   MOVSP          -4                             
  95943   JMP            96999                          
  95949   NOP                                           
  95951   CPTOPSP        -8, 4                          
  95959   CONST.I        17                             
  95965   EQUAL.II                                      
  95967   JZ             95999                          
  95973   CONST.I        3                              
  95979   CPDOWNSP       -8, 4                          
  95987   MOVSP          -4                             
  95993   JMP            96999                          
  95999   NOP                                           
  96001   CPTOPSP        -8, 4                          
  96009   CONST.I        18                             
  96015   EQUAL.II                                      
  96017   JZ             96049                          
  96023   CONST.I        16                             
  96029   CPDOWNSP       -8, 4                          
  96037   MOVSP          -4                             
  96043   JMP            96999                          
  96049   NOP                                           
  96051   CPTOPSP        -8, 4                          
  96059   CONST.I        19                             
  96065   EQUAL.II                                      
  96067   JZ             96099                          
  96073   CONST.I        15                             
  96079   CPDOWNSP       -8, 4                          
  96087   MOVSP          -4                             
  96093   JMP            96999                          
  96099   NOP                                           
  96101   CPTOPSP        -8, 4                          
  96109   CONST.I        20                             
  96115   EQUAL.II                                      
  96117   JZ             96149                          
  96123   CONST.I        13                             
  96129   CPDOWNSP       -8, 4                          
  96137   MOVSP          -4                             
  96143   JMP            96999                          
  96149   NOP                                           
  96151   CPTOPSP        -8, 4                          
  96159   CONST.I        21                             
  96165   EQUAL.II                                      
  96167   JZ             96199                          
  96173   CONST.I        14                             
  96179   CPDOWNSP       -8, 4                          
  96187   MOVSP          -4                             
  96193   JMP            96999                          
  96199   NOP                                           
  96201   CPTOPSP        -8, 4                          
  96209   CONST.I        22                             
  96215   EQUAL.II                                      
  96217   JZ             96249                          
  96223   CONST.I        30                             
  96229   CPDOWNSP       -8, 4                          
  96237   MOVSP          -4                             
  96243   JMP            96999                          
  96249   NOP                                           
  96251   CPTOPSP        -8, 4                          
  96259   CONST.I        23                             
  96265   EQUAL.II                                      
  96267   JZ             96299                          
  96273   CONST.I        12                             
  96279   CPDOWNSP       -8, 4                          
  96287   MOVSP          -4                             
  96293   JMP            96999                          
  96299   NOP                                           
  96301   CPTOPSP        -8, 4                          
  96309   CONST.I        24                             
  96315   EQUAL.II                                      
  96317   JZ             96349                          
  96323   CONST.I        22                             
  96329   CPDOWNSP       -8, 4                          
  96337   MOVSP          -4                             
  96343   JMP            96999                          
  96349   NOP                                           
  96351   CPTOPSP        -8, 4                          
  96359   CONST.I        25                             
  96365   EQUAL.II                                      
  96367   JZ             96399                          
  96373   CONST.I        26                             
  96379   CPDOWNSP       -8, 4                          
  96387   MOVSP          -4                             
  96393   JMP            96999                          
  96399   NOP                                           
  96401   CPTOPSP        -8, 4                          
  96409   CONST.I        26                             
  96415   EQUAL.II                                      
  96417   JZ             96449                          
  96423   CONST.I        6                              
  96429   CPDOWNSP       -8, 4                          
  96437   MOVSP          -4                             
  96443   JMP            96999                          
  96449   NOP                                           
  96451   CPTOPSP        -8, 4                          
  96459   CONST.I        27                             
  96465   EQUAL.II                                      
  96467   JZ             96499                          
  96473   CONST.I        31                             
  96479   CPDOWNSP       -8, 4                          
  96487   MOVSP          -4                             
  96493   JMP            96999                          
  96499   NOP                                           
  96501   CPTOPSP        -8, 4                          
  96509   CONST.I        28                             
  96515   EQUAL.II                                      
  96517   JZ             96549                          
  96523   CONST.I        8                              
  96529   CPDOWNSP       -8, 4                          
  96537   MOVSP          -4                             
  96543   JMP            96999                          
  96549   NOP                                           
  96551   CPTOPSP        -8, 4                          
  96559   CONST.I        29                             
  96565   EQUAL.II                                      
  96567   JZ             96599                          
  96573   CONST.I        32                             
  96579   CPDOWNSP       -8, 4                          
  96587   MOVSP          -4                             
  96593   JMP            96999                          
  96599   NOP                                           
  96601   CPTOPSP        -8, 4                          
  96609   CONST.I        30                             
  96615   EQUAL.II                                      
  96617   JZ             96649                          
  96623   CONST.I        4                              
  96629   CPDOWNSP       -8, 4                          
  96637   MOVSP          -4                             
  96643   JMP            96999                          
  96649   NOP                                           
  96651   CPTOPSP        -8, 4                          
  96659   CONST.I        31                             
  96665   EQUAL.II                                      
  96667   JZ             96699                          
  96673   CONST.I        5                              
  96679   CPDOWNSP       -8, 4                          
  96687   MOVSP          -4                             
  96693   JMP            96999                          
  96699   NOP                                           
  96701   CPTOPSP        -8, 4                          
  96709   CONST.I        32                             
  96715   EQUAL.II                                      
  96717   JZ             96749                          
  96723   CONST.I        2                              
  96729   CPDOWNSP       -8, 4                          
  96737   MOVSP          -4                             
  96743   JMP            96999                          
  96749   NOP                                           
  96751   CPTOPSP        -8, 4                          
  96759   CONST.I        33                             
  96765   EQUAL.II                                      
  96767   JZ             96799                          
  96773   CONST.I        1                              
  96779   CPDOWNSP       -8, 4                          
  96787   MOVSP          -4                             
  96793   JMP            96999                          
  96799   NOP                                           
  96801   CPTOPSP        -8, 4                          
  96809   CONST.I        34                             
  96815   EQUAL.II                                      
  96817   JZ             96849                          
  96823   CONST.I        0                              
  96829   CPDOWNSP       -8, 4                          
  96837   MOVSP          -4                             
  96843   JMP            96999                          
  96849   NOP                                           
  96851   CPTOPSP        -8, 4                          
  96859   CONST.I        35                             
  96865   EQUAL.II                                      
  96867   JZ             96899                          
  96873   CONST.I        23                             
  96879   CPDOWNSP       -8, 4                          
  96887   MOVSP          -4                             
  96893   JMP            96999                          
  96899   NOP                                           
  96901   CPTOPSP        -8, 4                          
  96909   CONST.I        36                             
  96915   EQUAL.II                                      
  96917   JZ             96949                          
  96923   CONST.I        29                             
  96929   CPDOWNSP       -8, 4                          
  96937   MOVSP          -4                             
  96943   JMP            96999                          
  96949   NOP                                           
  96951   CPTOPSP        -8, 4                          
  96959   CONST.I        37                             
  96965   EQUAL.II                                      
  96967   JZ             96999                          
  96973   CONST.I        7                              
  96979   CPDOWNSP       -8, 4                          
  96987   MOVSP          -4                             
  96993   JMP            96999                          
  96999   RSADD.E0                                      
  97001   CONST.I        0                              
  97007   CPTOPSP        -12, 4                         
  97015   ACTION         EffectPolymorph                
  97020   CPDOWNSP       -8, 4                          
  97028   MOVSP          -4                             
  97034   CONST.F        30                             
  97040   CONST.O        0x00000000                     
  97046   CPTOPSP        -12, 4                         
  97054   CONST.I        1                              
  97060   ACTION         ApplyEffectToObject            
  97065   MOVSP          -16                            
  97071   MOVSP          -4                             
  97077   RET                                           
  97079   RSADD.S                                       
  97081   CONST.I        1                              
  97087   CPTOPSP        -12, 4                         
  97095   ACTION         GetStringRight                 
  97100   CPDOWNSP       -8, 4                          
  97108   MOVSP          -4                             
  97114   RSADD.S                                       
  97116   CONST.S        ""                             
  97120   CPDOWNSP       -8, 4                          
  97128   MOVSP          -4                             
  97134   RSADD.S                                       
  97136   CONST.S        ""                             
  97140   CPDOWNSP       -8, 4                          
  97148   MOVSP          -4                             
  97154   RSADD.S                                       
  97156   CONST.S        ""                             
  97160   CPDOWNSP       -8, 4                          
  97168   MOVSP          -4                             
  97174   RSADD.S                                       
  97176   CONST.S        ""                             
  97180   CPDOWNSP       -8, 4                          
  97188   MOVSP          -4                             
  97194   RSADD.S                                       
  97196   CONST.S        ""                             
  97200   CPDOWNSP       -8, 4                          
  97208   MOVSP          -4                             
  97214   RSADD.S                                       
  97216   CONST.S        ""                             
  97220   CPDOWNSP       -8, 4                          
  97228   MOVSP          -4                             
  97234   RSADD.S                                       
  97236   CONST.S        ""                             
  97240   CPDOWNSP       -8, 4                          
  97248   MOVSP          -4                             
  97254   RSADD.S                                       
  97256   CONST.S        ""                             
  97260   CPDOWNSP       -8, 4                          
  97268   MOVSP          -4                             
  97274   RSADD.S                                       
  97276   CONST.S        ""                             
  97280   CPDOWNSP       -8, 4                          
  97288   MOVSP          -4                             
  97294   RSADD.S                                       
  97296   CONST.S        ""                             
  97300   CPDOWNSP       -8, 4                          
  97308   MOVSP          -4                             
  97314   RSADD.S                                       
  97316   CONST.S        ""                             
  97320   CPDOWNSP       -8, 4                          
  97328   MOVSP          -4                             
  97334   RSADD.S                                       
  97336   CONST.S        ""                             
  97340   CPDOWNSP       -8, 4                          
  97348   MOVSP          -4                             
  97354   RSADD.S                                       
  97356   CONST.S        ""                             
  97360   CPDOWNSP       -8, 4                          
  97368   MOVSP          -4                             
  97374   RSADD.S                                       
  97376   CONST.S        ""                             
  97380   CPDOWNSP       -8, 4                          
  97388   MOVSP          -4                             
  97394   RSADD.S                                       
  97396   CONST.S        ""                             
  97400   CPDOWNSP       -8, 4                          
  97408   MOVSP          -4                             
  97414   CONST.S        "Switch Scripts"               
  97433   CONST.I        0                              
  97439   CONST.O        0x00000000                     
  97445   ACTION         GetName                        
  97450   ADD.SS                                        
  97452   CONST.S        " to "                         
  97460   ADD.SS                                        
  97462   CPTOPSP        -68, 4                         
  97470   ADD.SS                                        
  97472   JSR            21544                          
  97478   CPTOPSP        -64, 4                         
  97486   CONST.S        "1"                            
  97491   EQUAL.SS                                      
  97493   JZ             97977                          
  97499   CONST.S        "nw_c2_defaulte"               
  97517   CPDOWNSP       -64, 4                         
  97525   MOVSP          -4                             
  97531   CONST.S        "nw_c2_default3"               
  97549   CPDOWNSP       -60, 4                         
  97557   MOVSP          -4                             
  97563   CONST.S        "nw_c2_default4"               
  97581   CPDOWNSP       -56, 4                         
  97589   MOVSP          -4                             
  97595   CONST.S        "nw_c2_default6"               
  97613   CPDOWNSP       -52, 4                         
  97621   MOVSP          -4                             
  97627   CONST.S        "nw_c2_default7"               
  97645   CPDOWNSP       -48, 4                         
  97653   MOVSP          -4                             
  97659   CONST.S        "nw_c2_default8"               
  97677   CPDOWNSP       -44, 4                         
  97685   MOVSP          -4                             
  97691   CONST.S        "nw_c2_default1"               
  97709   CPDOWNSP       -40, 4                         
  97717   MOVSP          -4                             
  97723   CONST.S        "nw_c2_default2"               
  97741   CPDOWNSP       -36, 4                         
  97749   MOVSP          -4                             
  97755   CONST.S        "nw_c2_default5"               
  97773   CPDOWNSP       -32, 4                         
  97781   MOVSP          -4                             
  97787   CONST.S        "nw_c2_defaulta"               
  97805   CPDOWNSP       -28, 4                         
  97813   MOVSP          -4                             
  97819   CONST.S        "nw_c2_default9"               
  97837   CPDOWNSP       -24, 4                         
  97845   MOVSP          -4                             
  97851   CONST.S        "nw_c2_defaultb"               
  97869   CPDOWNSP       -20, 4                         
  97877   MOVSP          -4                             
  97883   CONST.S        "nw_c2_defaultd"               
  97901   CPDOWNSP       -16, 4                         
  97909   MOVSP          -4                             
  97915   CONST.S        "nw_walk_wp"                   
  97929   CPDOWNSP       -12, 4                         
  97937   MOVSP          -4                             
  97943   CONST.S        "nw_walk_wp"                   
  97957   CPDOWNSP       -8, 4                          
  97965   MOVSP          -4                             
  97971   JMP            99882                          
  97977   NOP                                           
  97979   CPTOPSP        -64, 4                         
  97987   CONST.S        "2"                            
  97992   EQUAL.SS                                      
  97994   JZ             98413                          
  98000   CONST.S        "nw_ch_ace"                    
  98013   CPDOWNSP       -64, 4                         
  98021   MOVSP          -4                             
  98027   CONST.S        "nw_ch_ac3"                    
  98040   CPDOWNSP       -60, 4                         
  98048   MOVSP          -4                             
  98054   CONST.S        "nw_ch_ac4"                    
  98067   CPDOWNSP       -56, 4                         
  98075   MOVSP          -4                             
  98081   CONST.S        "nw_ch_ac6"                    
  98094   CPDOWNSP       -52, 4                         
  98102   MOVSP          -4                             
  98108   CONST.S        "nw_ch_ac7"                    
  98121   CPDOWNSP       -48, 4                         
  98129   MOVSP          -4                             
  98135   CONST.S        "nw_ch_ac8"                    
  98148   CPDOWNSP       -44, 4                         
  98156   MOVSP          -4                             
  98162   CONST.S        "nw_ch_ac1"                    
  98175   CPDOWNSP       -40, 4                         
  98183   MOVSP          -4                             
  98189   CONST.S        "nw_ch_ac2"                    
  98202   CPDOWNSP       -36, 4                         
  98210   MOVSP          -4                             
  98216   CONST.S        "nw_ch_ac5"                    
  98229   CPDOWNSP       -32, 4                         
  98237   MOVSP          -4                             
  98243   CONST.S        "nw_ch_aca"                    
  98256   CPDOWNSP       -28, 4                         
  98264   MOVSP          -4                             
  98270   CONST.S        "nw_ch_ac9"                    
  98283   CPDOWNSP       -24, 4                         
  98291   MOVSP          -4                             
  98297   CONST.S        "nw_ch_acb"                    
  98310   CPDOWNSP       -20, 4                         
  98318   MOVSP          -4                             
  98324   CONST.S        "nw_ch_acd"                    
  98337   CPDOWNSP       -16, 4                         
  98345   MOVSP          -4                             
  98351   CONST.S        "nw_walk_wp"                   
  98365   CPDOWNSP       -12, 4                         
  98373   MOVSP          -4                             
  98379   CONST.S        "nw_walk_wp"                   
  98393   CPDOWNSP       -8, 4                          
  98401   MOVSP          -4                             
  98407   JMP            99882                          
  98413   NOP                                           
  98415   CPTOPSP        -64, 4                         
  98423   CONST.S        "3"                            
  98428   EQUAL.SS                                      
  98430   JZ             98914                          
  98436   CONST.S        "nw_c2_defaulte"               
  98454   CPDOWNSP       -64, 4                         
  98462   MOVSP          -4                             
  98468   CONST.S        "nw_c2_default3"               
  98486   CPDOWNSP       -60, 4                         
  98494   MOVSP          -4                             
  98500   CONST.S        "nw_c2_default4"               
  98518   CPDOWNSP       -56, 4                         
  98526   MOVSP          -4                             
  98532   CONST.S        "nw_c2_default6"               
  98550   CPDOWNSP       -52, 4                         
  98558   MOVSP          -4                             
  98564   CONST.S        "nw_c2_default7"               
  98582   CPDOWNSP       -48, 4                         
  98590   MOVSP          -4                             
  98596   CONST.S        "nw_c2_default8"               
  98614   CPDOWNSP       -44, 4                         
  98622   MOVSP          -4                             
  98628   CONST.S        "gennpc_heartbe"..16           
  98648   CPDOWNSP       -40, 4                         
  98656   MOVSP          -4                             
  98662   CONST.S        "nw_c2_default2"               
  98680   CPDOWNSP       -36, 4                         
  98688   MOVSP          -4                             
  98694   CONST.S        "nw_c2_default5"               
  98712   CPDOWNSP       -32, 4                         
  98720   MOVSP          -4                             
  98726   CONST.S        "nw_c2_defaulta"               
  98744   CPDOWNSP       -28, 4                         
  98752   MOVSP          -4                             
  98758   CONST.S        "gennpc_spawn"                 
  98774   CPDOWNSP       -24, 4                         
  98782   MOVSP          -4                             
  98788   CONST.S        "nw_c2_defaultb"               
  98806   CPDOWNSP       -20, 4                         
  98814   MOVSP          -4                             
  98820   CONST.S        "nw_c2_defaultd"               
  98838   CPDOWNSP       -16, 4                         
  98846   MOVSP          -4                             
  98852   CONST.S        "nw_walk_wp"                   
  98866   CPDOWNSP       -12, 4                         
  98874   MOVSP          -4                             
  98880   CONST.S        "nw_walk_wp"                   
  98894   CPDOWNSP       -8, 4                          
  98902   MOVSP          -4                             
  98908   JMP            99882                          
  98914   NOP                                           
  98916   CPTOPSP        -64, 4                         
  98924   CONST.S        "4"                            
  98929   EQUAL.SS                                      
  98931   JZ             99413                          
  98937   CONST.S        "nw_c2_defaulte"               
  98955   CPDOWNSP       -64, 4                         
  98963   MOVSP          -4                             
  98969   CONST.S        "nw_c2_default3"               
  98987   CPDOWNSP       -60, 4                         
  98995   MOVSP          -4                             
  99001   CONST.S        "nw_c2_default4"               
  99019   CPDOWNSP       -56, 4                         
  99027   MOVSP          -4                             
  99033   CONST.S        "nw_c2_default6"               
  99051   CPDOWNSP       -52, 4                         
  99059   MOVSP          -4                             
  99065   CONST.S        "nw_c2_default7"               
  99083   CPDOWNSP       -48, 4                         
  99091   MOVSP          -4                             
  99097   CONST.S        "nw_c2_default8"               
  99115   CPDOWNSP       -44, 4                         
  99123   MOVSP          -4                             
  99129   CONST.S        "npcactp_heart"                
  99146   CPDOWNSP       -40, 4                         
  99154   MOVSP          -4                             
  99160   CONST.S        "nw_c2_default2"               
  99178   CPDOWNSP       -36, 4                         
  99186   MOVSP          -4                             
  99192   CONST.S        "gennpc_attacke"               
  99211   CPDOWNSP       -32, 4                         
  99219   MOVSP          -4                             
  99225   CONST.S        "nw_c2_defaulta"               
  99243   CPDOWNSP       -28, 4                         
  99251   MOVSP          -4                             
  99257   CONST.S        "gennpc_spawn"                 
  99273   CPDOWNSP       -24, 4                         
  99281   MOVSP          -4                             
  99287   CONST.S        "nw_c2_defaultb"               
  99305   CPDOWNSP       -20, 4                         
  99313   MOVSP          -4                             
  99319   CONST.S        "nw_c2_defaultd"               
  99337   CPDOWNSP       -16, 4                         
  99345   MOVSP          -4                             
  99351   CONST.S        "nw_walk_wp"                   
  99365   CPDOWNSP       -12, 4                         
  99373   MOVSP          -4                             
  99379   CONST.S        "nw_walk_wp"                   
  99393   CPDOWNSP       -8, 4                          
  99401   MOVSP          -4                             
  99407   JMP            99882                          
  99413   NOP                                           
  99415   CPTOPSP        -64, 4                         
  99423   CONST.S        "5"                            
  99428   EQUAL.SS                                      
  99430   JZ             99882                          
  99436   CONST.S        "cb_blocked"                   
  99450   CPDOWNSP       -64, 4                         
  99458   MOVSP          -4                             
  99464   CONST.S        "cb_combatend"                 
  99480   CPDOWNSP       -60, 4                         
  99488   MOVSP          -4                             
  99494   CONST.S        "cb_conversatio"               
  99513   CPDOWNSP       -56, 4                         
  99521   MOVSP          -4                             
  99527   CONST.S        "cb_damaged"                   
  99541   CPDOWNSP       -52, 4                         
  99549   MOVSP          -4                             
  99555   CONST.S        "cb_death"                     
  99567   CPDOWNSP       -48, 4                         
  99575   MOVSP          -4                             
  99581   CONST.S        "cb_disturbed"                 
  99597   CPDOWNSP       -44, 4                         
  99605   MOVSP          -4                             
  99611   CONST.S        "cb_heartbeat"                 
  99627   CPDOWNSP       -40, 4                         
  99635   MOVSP          -4                             
  99641   CONST.S        "cb_perception"                
  99658   CPDOWNSP       -36, 4                         
  99666   MOVSP          -4                             
  99672   CONST.S        "cb_attacked"                  
  99687   CPDOWNSP       -32, 4                         
  99695   MOVSP          -4                             
  99701   CONST.S        "cb_rested"                    
  99714   CPDOWNSP       -28, 4                         
  99722   MOVSP          -4                             
  99728   CONST.S        "cb_spawn"                     
  99740   CPDOWNSP       -24, 4                         
  99748   MOVSP          -4                             
  99754   CONST.S        "cb_spellcast"                 
  99770   CPDOWNSP       -20, 4                         
  99778   MOVSP          -4                             
  99784   CONST.S        "cb_userdefined"               
  99802   CPDOWNSP       -16, 4                         
  99810   MOVSP          -4                             
  99816   CONST.S        "cb_talk_end"                  
  99831   CPDOWNSP       -12, 4                         
  99839   MOVSP          -4                             
  99845   CONST.S        "cb_talk_abort"                
  99862   CPDOWNSP       -8, 4                          
  99870   MOVSP          -4                             
  99876   JMP            99882                          
  99882   CONST.S        "$1"                           
  99888   CPTOPSP        -64, 4                         
  99896   ADD.SS                                        
  99898   JSR            65999                          
  99904   CONST.S        "$2"                           
  99910   CPTOPSP        -60, 4                         
  99918   ADD.SS                                        
  99920   JSR            65999                          
  99926   CONST.S        "$3"                           
  99932   CPTOPSP        -56, 4                         
  99940   ADD.SS                                        
  99942   JSR            65999                          
  99948   CONST.S        "$4"                           
  99954   CPTOPSP        -52, 4                         
  99962   ADD.SS                                        
  99964   JSR            65999                          
  99970   CONST.S        "$5"                           
  99976   CPTOPSP        -48, 4                         
  99984   ADD.SS                                        
  99986   JSR            65999                          
  99992   CONST.S        "$6"                           
  99998   CPTOPSP        -44, 4                         
  100006  ADD.SS                                        
  100008  JSR            65999                          
  100014  CONST.S        "$7"                           
  100020  CPTOPSP        -40, 4                         
  100028  ADD.SS                                        
  100030  JSR            65999                          
  100036  CONST.S        "$8"                           
  100042  CPTOPSP        -36, 4                         
  100050  ADD.SS                                        
  100052  JSR            65999                          
  100058  CONST.S        "$9"                           
  100064  CPTOPSP        -32, 4                         
  100072  ADD.SS                                        
  100074  JSR            65999                          
  100080  CONST.S        "$A"                           
  100086  CPTOPSP        -28, 4                         
  100094  ADD.SS                                        
  100096  JSR            65999                          
  100102  CONST.S        "$B"                           
  100108  CPTOPSP        -24, 4                         
  100116  ADD.SS                                        
  100118  JSR            65999                          
  100124  CONST.S        "$C"                           
  100130  CPTOPSP        -20, 4                         
  100138  ADD.SS                                        
  100140  JSR            65999                          
  100146  CONST.S        "$D"                           
  100152  CPTOPSP        -16, 4                         
  100160  ADD.SS                                        
  100162  JSR            65999                          
  100168  CONST.S        "$E"                           
  100174  CPTOPSP        -12, 4                         
  100182  ADD.SS                                        
  100184  JSR            65999                          
  100190  CONST.S        "$F"                           
  100196  CPTOPSP        -8, 4                          
  100204  ADD.SS                                        
  100206  JSR            65999                          
  100212  MOVSP          -64                            
  100218  MOVSP          -4                             
  100224  RET                                           
  100226  RSADD.S                                       
  100228  CPTOPSP        -8, 4                          
  100236  CPDOWNSP       -8, 4                          
  100244  MOVSP          -4                             
  100250  RSADD.S                                       
  100252  RSADD.S                                       
  100254  CPTOPSP        -12, 4                         
  100262  ACTION         GetStringLength                
  100267  CONST.I        2                              
  100273  SUB.II                                        
  100275  CPTOPSP        -16, 4                         
  100283  ACTION         GetStringRight                 
  100288  CPDOWNSP       -16, 4                         
  100296  MOVSP          -4                             
  100302  CONST.I        3                              
  100308  CPTOPSP        -16, 4                         
  100316  ACTION         GetStringLeft                  
  100321  CPDOWNSP       -12, 4                         
  100329  MOVSP          -4                             
  100335  CPTOPSP        -12, 4                         
  100343  ACTION         GetStringLength                
  100348  CONST.I        3                              
  100354  SUB.II                                        
  100356  CPTOPSP        -16, 4                         
  100364  ACTION         GetStringRight                 
  100369  CPDOWNSP       -8, 4                          
  100377  MOVSP          -4                             
  100383  CONST.I        0                              
  100389  JZ             100472                         
  100395  CONST.O        0x00000000                     
  100401  ACTION         GetTag                         
  100406  CONST.S        " Beam Effect #"               
  100424  ADD.SS                                        
  100426  CPTOPSP        -12, 4                         
  100434  ADD.SS                                        
  100436  CONST.S        " Target:"                     
  100448  ADD.SS                                        
  100450  CPTOPSP        -8, 4                          
  100458  ADD.SS                                        
  100460  JSR            21544                          
  100466  JMP            100472                         
  100472  RSADD.E0                                      
  100474  CONST.I        0                              
  100480  CONST.I        0                              
  100486  CONST.O        0x00000000                     
  100492  CPTOPSP        -24, 4                         
  100500  ACTION         StringToInt                    
  100505  ACTION         EffectBeam                     
  100510  CPDOWNSP       -8, 4                          
  100518  MOVSP          -4                             
  100524  RSADD.O                                       
  100526  CONST.I        1                              
  100532  CONST.O        0x00000000                     
  100538  CPTOPSP        -20, 4                         
  100546  ACTION         GetNearestObjectByTag          
  100551  CPDOWNSP       -8, 4                          
  100559  MOVSP          -4                             
  100565  CPTOPSP        -4, 4                          
  100573  CONST.O        0x00000001                     
  100579  NEQUAL.OO                                     
  100581  JZ             100626                         
  100587  CONST.F        4                              
  100593  CPTOPSP        -8, 4                          
  100601  CPTOPSP        -16, 4                         
  100609  CONST.I        1                              
  100615  ACTION         ApplyEffectToObject            
  100620  JMP            100626                         
  100626  MOVSP          -20                            
  100632  MOVSP          -4                             
  100638  RET                                           
  100640  RSADD.S                                       
  100642  CPTOPSP        -8, 4                          
  100650  CPDOWNSP       -8, 4                          
  100658  MOVSP          -4                             
  100664  CPTOPSP        -4, 4                          
  100672  ACTION         GetStringLength                
  100677  CONST.I        2                              
  100683  SUB.II                                        
  100685  CPTOPSP        -8, 4                          
  100693  ACTION         GetStringRight                 
  100698  CPDOWNSP       -8, 4                          
  100706  MOVSP          -4                             
  100712  CONST.I        2                              
  100718  CPTOPSP        -8, 4                          
  100726  ACTION         GetStringLeft                  
  100731  CONST.S        "AR"                           
  100737  EQUAL.SS                                      
  100739  JZ             100799                         
  100745  CPTOPSP        -4, 4                          
  100753  ACTION         GetStringLength                
  100758  CONST.I        2                              
  100764  SUB.II                                        
  100766  CPTOPSP        -8, 4                          
  100774  ACTION         GetStringRight                 
  100779  CPDOWNSP       -8, 4                          
  100787  MOVSP          -4                             
  100793  JMP            100799                         
  100799  RSADD.S                                       
  100801  CONST.I        3                              
  100807  CPTOPSP        -12, 4                         
  100815  ACTION         GetStringLeft                  
  100820  CPDOWNSP       -8, 4                          
  100828  MOVSP          -4                             
  100834  RSADD.S                                       
  100836  CPTOPSP        -12, 4                         
  100844  ACTION         GetStringLength                
  100849  CONST.I        3                              
  100855  SUB.II                                        
  100857  CPTOPSP        -16, 4                         
  100865  ACTION         GetStringRight                 
  100870  CPDOWNSP       -8, 4                          
  100878  MOVSP          -4                             
  100884  RSADD.O                                       
  100886  CONST.I        1                              
  100892  CONST.O        0x00000000                     
  100898  CPTOPSP        -16, 4                         
  100906  ACTION         GetNearestObjectByTag          
  100911  CPDOWNSP       -8, 4                          
  100919  MOVSP          -4                             
  100925  RSADD.E0                                      
  100927  CONST.I        0                              
  100933  CPTOPSP        -20, 4                         
  100941  ACTION         StringToInt                    
  100946  ACTION         EffectVisualEffect             
  100951  CPDOWNSP       -8, 4                          
  100959  MOVSP          -4                             
  100965  CPTOPSP        -8, 4                          
  100973  CONST.O        0x00000001                     
  100979  NEQUAL.OO                                     
  100981  JZ             101031                         
  100987  CONST.F        5                              
  100993  CPTOPSP        -12, 4                         
  101001  ACTION         GetLocation                    
  101006  CPTOPSP        -12, 4                         
  101014  CONST.I        1                              
  101020  ACTION         ApplyEffectAtLocation          
  101025  JMP            101031                         
  101031  MOVSP          -20                            
  101037  MOVSP          -4                             
  101043  RET                                           
  101045  RSADD.S                                       
  101047  CPTOPSP        -8, 4                          
  101055  CPDOWNSP       -8, 4                          
  101063  MOVSP          -4                             
  101069  RSADD.S                                       
  101071  CONST.S        ""                             
  101075  CPDOWNSP       -8, 4                          
  101083  MOVSP          -4                             
  101089  RSADD.S                                       
  101091  CONST.S        ""                             
  101095  CPDOWNSP       -8, 4                          
  101103  MOVSP          -4                             
  101109  RSADD.I                                       
  101111  CONST.S        "nPFXCount"                    
  101124  CONST.O        0x00000000                     
  101130  ACTION         GetLocalInt                    
  101135  CPDOWNSP       -8, 4                          
  101143  MOVSP          -4                             
  101149  RSADD.I                                       
  101151  CONST.S        "nPFXLCount"                   
  101165  CONST.O        0x00000000                     
  101171  ACTION         GetLocalInt                    
  101176  CPDOWNSP       -8, 4                          
  101184  MOVSP          -4                             
  101190  CPTOPSP        -8, 4                          
  101198  CONST.S        "nPFXLCount"                   
  101212  CONST.O        0x00000000                     
  101218  ACTION         SetLocalInt                    
  101223  CPTOPSP        -8, 4                          
  101231  CPTOPSP        -8, 4                          
  101239  EQUAL.II                                      
  101241  JZ             101788                         
  101247  RSADD.O                                       
  101249  CONST.O        0x00000000                     
  101255  CPDOWNSP       -8, 4                          
  101263  MOVSP          -4                             
  101269  CPTOPSP        -24, 4                         
  101277  ACTION         GetStringLength                
  101282  CONST.I        2                              
  101288  SUB.II                                        
  101290  CPTOPSP        -28, 4                         
  101298  ACTION         GetStringRight                 
  101303  CPDOWNSP       -28, 4                         
  101311  MOVSP          -4                             
  101317  CONST.I        1                              
  101323  CPTOPSP        -28, 4                         
  101331  ACTION         GetStringLeft                  
  101336  CONST.S        "X"                            
  101341  EQUAL.SS                                      
  101343  JZ             101403                         
  101349  CPTOPSP        -24, 4                         
  101357  ACTION         GetStringLength                
  101362  CONST.I        1                              
  101368  SUB.II                                        
  101370  CPTOPSP        -28, 4                         
  101378  ACTION         GetStringRight                 
  101383  CPDOWNSP       -28, 4                         
  101391  MOVSP          -4                             
  101397  JMP            101403                         
  101403  CONST.I        1                              
  101409  CPTOPSP        -28, 4                         
  101417  ACTION         GetStringLeft                  
  101422  CONST.S        "/"                            
  101427  NEQUAL.SS                                     
  101429  CPTOPSP        -4, 4                          
  101437  JZ             101466                         
  101443  CPTOPSP        -28, 4                         
  101451  ACTION         GetStringLength                
  101456  CONST.I        0                              
  101462  GT.II                                         
  101464  LOGAND.II                                     
  101466  JZ             101569                         
  101472  CPTOPSP        -20, 4                         
  101480  CONST.I        1                              
  101486  CPTOPSP        -32, 4                         
  101494  ACTION         GetStringLeft                  
  101499  ADD.SS                                        
  101501  CPDOWNSP       -24, 4                         
  101509  MOVSP          -4                             
  101515  CPTOPSP        -24, 4                         
  101523  ACTION         GetStringLength                
  101528  CONST.I        1                              
  101534  SUB.II                                        
  101536  CPTOPSP        -28, 4                         
  101544  ACTION         GetStringRight                 
  101549  CPDOWNSP       -28, 4                         
  101557  MOVSP          -4                             
  101563  JMP            101403                         
  101569  CPTOPSP        -24, 4                         
  101577  ACTION         GetStringLength                
  101582  CONST.I        0                              
  101588  GT.II                                         
  101590  JZ             101650                         
  101596  CPTOPSP        -24, 4                         
  101604  ACTION         GetStringLength                
  101609  CONST.I        1                              
  101615  SUB.II                                        
  101617  CPTOPSP        -28, 4                         
  101625  ACTION         GetStringRight                 
  101630  CPDOWNSP       -20, 4                         
  101638  MOVSP          -4                             
  101644  JMP            101650                         
  101650  STORESTATE.E0  60, 28                         
  101660  JMP            101700                         
  101666  CPTOPSP        -16, 4                         
  101674  ACTION         StringToInt                    
  101679  CPTOPSP        -24, 4                         
  101687  ACTION         StringToInt                    
  101692  JSR            101802                         
  101698  RET                                           
  101700  CPTOPSP        -4, 4                          
  101708  ACTION         AssignCommand                  
  101713  CONST.I        0                              
  101719  CONST.S        "nPFXCount"                    
  101732  CONST.O        0x00000000                     
  101738  ACTION         SetLocalInt                    
  101743  CONST.I        1                              
  101749  NEG.I                                         
  101751  CONST.S        "nPFXLCount"                   
  101765  CONST.O        0x00000000                     
  101771  ACTION         SetLocalInt                    
  101776  MOVSP          -4                             
  101782  JMP            101788                         
  101788  MOVSP          -20                            
  101794  MOVSP          -4                             
  101800  RET                                           
  101802  RSADD.E0                                      
  101804  CONST.I        0                              
  101810  CPTOPSP        -12, 4                         
  101818  ACTION         EffectVisualEffect             
  101823  CPDOWNSP       -8, 4                          
  101831  MOVSP          -4                             
  101837  RSADD.F                                       
  101839  CPTOPSP        -16, 4                         
  101847  ACTION         IntToFloat                     
  101852  CONST.F        0.2                            
  101858  MUL.FF                                        
  101860  CPDOWNSP       -8, 4                          
  101868  MOVSP          -4                             
  101874  RSADD.O                                       
  101876  CONST.O        0x00000000                     
  101882  CPDOWNSP       -8, 4                          
  101890  MOVSP          -4                             
  101896  RSADD.I                                       
  101898  CONST.S        "nPFXCount"                    
  101911  CONST.O        0x00000000                     
  101917  ACTION         GetLocalInt                    
  101922  CPDOWNSP       -8, 4                          
  101930  MOVSP          -4                             
  101936  CPTOPSP        -4, 4                          
  101944  INCSP.I        -8                             
  101950  MOVSP          -4                             
  101956  CPTOPSP        -4, 4                          
  101964  CONST.S        "nPFXCount"                    
  101977  CONST.O        0x00000000                     
  101983  ACTION         SetLocalInt                    
  101988  CONST.F        30                             
  101994  CPTOPSP        -12, 4                         
  102002  CPTOPSP        -24, 4                         
  102010  CONST.I        1                              
  102016  ACTION         ApplyEffectToObject            
  102021  STORESTATE.E0  60, 24                         
  102031  JMP            102092                         
  102037  STORESTATE.E0  60, 24                         
  102047  JMP            102077                         
  102053  CPTOPSP        -24, 4                         
  102061  CPTOPSP        -24, 4                         
  102069  JSR            101802                         
  102075  RET                                           
  102077  CPTOPSP        -8, 4                          
  102085  ACTION         AssignCommand                  
  102090  RET                                           
  102092  CPTOPSP        -12, 4                         
  102100  ACTION         DelayCommand                   
  102105  MOVSP          -16                            
  102111  MOVSP          -8                             
  102117  RET                                           
  102119  RSADD.S                                       
  102121  CPTOPSP        -8, 4                          
  102129  CPDOWNSP       -8, 4                          
  102137  MOVSP          -4                             
  102143  RSADD.O                                       
  102145  CONST.I        2                              
  102151  CPTOPSP        -12, 4                         
  102159  ACTION         GetStringLeft                  
  102164  CONST.S        "TK"                           
  102170  EQUAL.SS                                      
  102172  JZ             102234                         
  102178  CPTOPSP        -8, 4                          
  102186  CPTOPSP        -12, 4                         
  102194  ACTION         GetStringLength                
  102199  CONST.I        2                              
  102205  SUB.II                                        
  102207  CPTOPSP        -16, 4                         
  102215  ACTION         GetStringRight                 
  102220  EQUAL.SS                                      
  102222  MOVSP          -4                             
  102228  JMP            102325                         
  102234  NOP                                           
  102236  CONST.I        4                              
  102242  CPTOPSP        -12, 4                         
  102250  ACTION         GetStringLeft                  
  102255  CONST.S        "TAKE"                         
  102263  EQUAL.SS                                      
  102265  JZ             102325                         
  102271  CPTOPSP        -8, 4                          
  102279  ACTION         GetStringLength                
  102284  CONST.I        4                              
  102290  SUB.II                                        
  102292  CPTOPSP        -12, 4                         
  102300  ACTION         GetStringRight                 
  102305  CPDOWNSP       -12, 4                         
  102313  MOVSP          -4                             
  102319  JMP            102325                         
  102325  CONST.I        1                              
  102331  CONST.O        0x00000000                     
  102337  CPTOPSP        -16, 4                         
  102345  ACTION         GetNearestObjectByTag          
  102350  CPDOWNSP       -8, 4                          
  102358  MOVSP          -4                             
  102364  CONST.I        0                              
  102370  JZ             102456                         
  102376  CONST.O        0x00000000                     
  102382  ACTION         GetTag                         
  102387  CONST.S        " Take \'"                     
  102398  ADD.SS                                        
  102400  CPTOPSP        -12, 4                         
  102408  ADD.SS                                        
  102410  CONST.S        "\' NAME:"                     
  102421  ADD.SS                                        
  102423  CONST.I        0                              
  102429  CPTOPSP        -12, 4                         
  102437  ACTION         GetName                        
  102442  ADD.SS                                        
  102444  JSR            21544                          
  102450  JMP            102456                         
  102456  CONST.O        0x00000000                     
  102462  CPTOPSP        -8, 4                          
  102470  ACTION         GetDistanceBetween             
  102475  CONST.F        9.9                            
  102481  GT.FF                                         
  102483  JZ             102515                         
  102489  CONST.O        0x00000001                     
  102495  CPDOWNSP       -8, 4                          
  102503  MOVSP          -4                             
  102509  JMP            102515                         
  102515  CPTOPSP        -4, 4                          
  102523  CONST.O        0x00000001                     
  102529  NEQUAL.OO                                     
  102531  JZ             102556                         
  102537  CPTOPSP        -4, 4                          
  102545  ACTION         ActionPickUpItem               
  102550  JMP            102556                         
  102556  MOVSP          -8                             
  102562  MOVSP          -4                             
  102568  RET                                           
  102570  RSADD.O                                       
  102572  CONST.S        "oMonitor"                     
  102584  CONST.O        0x00000000                     
  102590  ACTION         GetLocalObject                 
  102595  CPDOWNSP       -8, 4                          
  102603  MOVSP          -4                             
  102609  CPTOPSP        -4, 4                          
  102617  CONST.O        0x00000001                     
  102623  EQUAL.OO                                      
  102625  JZ             102763                         
  102631  CONST.S        ""                             
  102635  CONST.I        0                              
  102641  CONST.O        0x00000000                     
  102647  ACTION         GetLocation                    
  102652  CONST.S        "npcact_marea_m"..16           
  102672  CONST.I        64                             
  102678  ACTION         CreateObject                   
  102683  CPDOWNSP       -8, 4                          
  102691  MOVSP          -4                             
  102697  CPTOPSP        -4, 4                          
  102705  CONST.S        "oMonitor"                     
  102717  CONST.O        0x00000000                     
  102723  ACTION         SetLocalObject                 
  102728  CONST.O        0x00000000                     
  102734  CONST.S        "oOwner"                       
  102744  CPTOPSP        -12, 4                         
  102752  ACTION         SetLocalObject                 
  102757  JMP            102763                         
  102763  MOVSP          -4                             
  102769  RET                                           
