  0    JSR       8                      
  6    RET                              
  8    RSADD.O                          
  10   ACTION    GetPCSpeaker           
  15   CPDOWNSP  -8, 4                  
  23   MOVSP     -4                     
  29   RSADD.O                          
  31   CONST.I   1                      
  37   CPTOPSP   -12, 4                 
  45   CONST.S   "Edwin"                
  54   ACTION    GetNearestObjectByTag  
  59   CPDOWNSP  -8, 4                  
  67   MOVSP     -4                     
  73   CPTOPSP   -4, 4                  
  81   ACTION    GetIsObjectValid       
  86   JZ        131                    
  92   CONST.I   0                      
  98   CONST.I   0                      
  104  CPTOPSP   -16, 4                 
  112  CPTOPSP   -16, 4                 
  120  ACTION    OpenStore              
  125  JMP       131                    
  131  MOVSP     -8                     
  137  RET                              
