-- Seed data for SnapRetail Store

INSERT INTO store_products
(product_id, product_name, category, sub_category, gender, primary_color, secondary_color,
 style, occasion, season, age_group, price, available_sizes, stock_quantity, image_path, description)
VALUES
('SR-F001','Emerald Elegance Dress','Dress','Midi Dress','Female','Emerald Green','Gold','Elegant','Party','All Season','18-30',1499,'{S,M,L,XL}',8,'/products/SR-F001.jpg','Elegant emerald midi dress for evening and party styling.')
ON CONFLICT (product_id) DO UPDATE SET
 product_name=EXCLUDED.product_name,
 category=EXCLUDED.category,
 sub_category=EXCLUDED.sub_category,
 gender=EXCLUDED.gender,
 primary_color=EXCLUDED.primary_color,
 secondary_color=EXCLUDED.secondary_color,
 style=EXCLUDED.style,
 occasion=EXCLUDED.occasion,
 season=EXCLUDED.season,
 age_group=EXCLUDED.age_group,
 price=EXCLUDED.price,
 available_sizes=EXCLUDED.available_sizes,
 stock_quantity=EXCLUDED.stock_quantity,
 image_path=EXCLUDED.image_path,
 description=EXCLUDED.description,
 updated_at=CURRENT_TIMESTAMP;


INSERT INTO store_products
(product_id, product_name, category, sub_category, gender, primary_color, secondary_color,
 style, occasion, season, age_group, price, available_sizes, stock_quantity, image_path, description)
VALUES
('SR-F002','Burgundy Party Dress','Dress','Midi Dress','Female','Burgundy','Black','Elegant','Party','All Season','18-35',1699,'{S,M,L}',6,'/products/SR-F002.jpg','Rich burgundy party dress with a sophisticated silhouette.')
ON CONFLICT (product_id) DO UPDATE SET
 product_name=EXCLUDED.product_name,
 category=EXCLUDED.category,
 sub_category=EXCLUDED.sub_category,
 gender=EXCLUDED.gender,
 primary_color=EXCLUDED.primary_color,
 secondary_color=EXCLUDED.secondary_color,
 style=EXCLUDED.style,
 occasion=EXCLUDED.occasion,
 season=EXCLUDED.season,
 age_group=EXCLUDED.age_group,
 price=EXCLUDED.price,
 available_sizes=EXCLUDED.available_sizes,
 stock_quantity=EXCLUDED.stock_quantity,
 image_path=EXCLUDED.image_path,
 description=EXCLUDED.description,
 updated_at=CURRENT_TIMESTAMP;


INSERT INTO store_products
(product_id, product_name, category, sub_category, gender, primary_color, secondary_color,
 style, occasion, season, age_group, price, available_sizes, stock_quantity, image_path, description)
VALUES
('SR-F003','Sage Casual Dress','Dress','Casual Dress','Female','Sage Green','Ivory','Casual','Casual','Spring/Summer','18-30',1299,'{S,M,L,XL}',10,'/products/SR-F003.jpg','Relaxed sage-green dress for everyday styling.')
ON CONFLICT (product_id) DO UPDATE SET
 product_name=EXCLUDED.product_name,
 category=EXCLUDED.category,
 sub_category=EXCLUDED.sub_category,
 gender=EXCLUDED.gender,
 primary_color=EXCLUDED.primary_color,
 secondary_color=EXCLUDED.secondary_color,
 style=EXCLUDED.style,
 occasion=EXCLUDED.occasion,
 season=EXCLUDED.season,
 age_group=EXCLUDED.age_group,
 price=EXCLUDED.price,
 available_sizes=EXCLUDED.available_sizes,
 stock_quantity=EXCLUDED.stock_quantity,
 image_path=EXCLUDED.image_path,
 description=EXCLUDED.description,
 updated_at=CURRENT_TIMESTAMP;


INSERT INTO store_products
(product_id, product_name, category, sub_category, gender, primary_color, secondary_color,
 style, occasion, season, age_group, price, available_sizes, stock_quantity, image_path, description)
VALUES
('SR-F004','Navy Wrap Dress','Dress','Wrap Dress','Female','Deep Navy','Ivory','Smart Casual','Office','All Season','20-40',1599,'{S,M,L}',5,'/products/SR-F004.jpg','Classic navy wrap dress suitable for office and smart-casual looks.')
ON CONFLICT (product_id) DO UPDATE SET
 product_name=EXCLUDED.product_name,
 category=EXCLUDED.category,
 sub_category=EXCLUDED.sub_category,
 gender=EXCLUDED.gender,
 primary_color=EXCLUDED.primary_color,
 secondary_color=EXCLUDED.secondary_color,
 style=EXCLUDED.style,
 occasion=EXCLUDED.occasion,
 season=EXCLUDED.season,
 age_group=EXCLUDED.age_group,
 price=EXCLUDED.price,
 available_sizes=EXCLUDED.available_sizes,
 stock_quantity=EXCLUDED.stock_quantity,
 image_path=EXCLUDED.image_path,
 description=EXCLUDED.description,
 updated_at=CURRENT_TIMESTAMP;


INSERT INTO store_products
(product_id, product_name, category, sub_category, gender, primary_color, secondary_color,
 style, occasion, season, age_group, price, available_sizes, stock_quantity, image_path, description)
VALUES
('SR-F005','Ivory Blouse','Top','Blouse','Female','Ivory','Gold','Classic','Formal','All Season','18-40',899,'{S,M,L,XL}',12,'/products/SR-F005.jpg','Clean ivory blouse that pairs with multiple bottoms.')
ON CONFLICT (product_id) DO UPDATE SET
 product_name=EXCLUDED.product_name,
 category=EXCLUDED.category,
 sub_category=EXCLUDED.sub_category,
 gender=EXCLUDED.gender,
 primary_color=EXCLUDED.primary_color,
 secondary_color=EXCLUDED.secondary_color,
 style=EXCLUDED.style,
 occasion=EXCLUDED.occasion,
 season=EXCLUDED.season,
 age_group=EXCLUDED.age_group,
 price=EXCLUDED.price,
 available_sizes=EXCLUDED.available_sizes,
 stock_quantity=EXCLUDED.stock_quantity,
 image_path=EXCLUDED.image_path,
 description=EXCLUDED.description,
 updated_at=CURRENT_TIMESTAMP;


INSERT INTO store_products
(product_id, product_name, category, sub_category, gender, primary_color, secondary_color,
 style, occasion, season, age_group, price, available_sizes, stock_quantity, image_path, description)
VALUES
('SR-F006','Rose Pink Top','Top','Top','Female','Rose Pink','White','Casual','Casual','Spring/Summer','18-28',799,'{S,M,L}',9,'/products/SR-F006.jpg','Soft rose-pink top for a youthful casual look.')
ON CONFLICT (product_id) DO UPDATE SET
 product_name=EXCLUDED.product_name,
 category=EXCLUDED.category,
 sub_category=EXCLUDED.sub_category,
 gender=EXCLUDED.gender,
 primary_color=EXCLUDED.primary_color,
 secondary_color=EXCLUDED.secondary_color,
 style=EXCLUDED.style,
 occasion=EXCLUDED.occasion,
 season=EXCLUDED.season,
 age_group=EXCLUDED.age_group,
 price=EXCLUDED.price,
 available_sizes=EXCLUDED.available_sizes,
 stock_quantity=EXCLUDED.stock_quantity,
 image_path=EXCLUDED.image_path,
 description=EXCLUDED.description,
 updated_at=CURRENT_TIMESTAMP;


INSERT INTO store_products
(product_id, product_name, category, sub_category, gender, primary_color, secondary_color,
 style, occasion, season, age_group, price, available_sizes, stock_quantity, image_path, description)
VALUES
('SR-F007','Olive Wide-Leg Trousers','Bottom','Trousers','Female','Olive','None','Modern','Casual','All Season','18-35',1099,'{S,M,L,XL}',7,'/products/SR-F007.jpg','Olive wide-leg trousers for contemporary outfit combinations.')
ON CONFLICT (product_id) DO UPDATE SET
 product_name=EXCLUDED.product_name,
 category=EXCLUDED.category,
 sub_category=EXCLUDED.sub_category,
 gender=EXCLUDED.gender,
 primary_color=EXCLUDED.primary_color,
 secondary_color=EXCLUDED.secondary_color,
 style=EXCLUDED.style,
 occasion=EXCLUDED.occasion,
 season=EXCLUDED.season,
 age_group=EXCLUDED.age_group,
 price=EXCLUDED.price,
 available_sizes=EXCLUDED.available_sizes,
 stock_quantity=EXCLUDED.stock_quantity,
 image_path=EXCLUDED.image_path,
 description=EXCLUDED.description,
 updated_at=CURRENT_TIMESTAMP;


INSERT INTO store_products
(product_id, product_name, category, sub_category, gender, primary_color, secondary_color,
 style, occasion, season, age_group, price, available_sizes, stock_quantity, image_path, description)
VALUES
('SR-M001','Navy Smart Shirt','Shirt','Formal Shirt','Male','Deep Navy','White','Smart Casual','Office','All Season','20-40',899,'{M,L,XL,XXL}',11,'/products/SR-M001.jpg','Navy shirt for smart-casual and office outfits.')
ON CONFLICT (product_id) DO UPDATE SET
 product_name=EXCLUDED.product_name,
 category=EXCLUDED.category,
 sub_category=EXCLUDED.sub_category,
 gender=EXCLUDED.gender,
 primary_color=EXCLUDED.primary_color,
 secondary_color=EXCLUDED.secondary_color,
 style=EXCLUDED.style,
 occasion=EXCLUDED.occasion,
 season=EXCLUDED.season,
 age_group=EXCLUDED.age_group,
 price=EXCLUDED.price,
 available_sizes=EXCLUDED.available_sizes,
 stock_quantity=EXCLUDED.stock_quantity,
 image_path=EXCLUDED.image_path,
 description=EXCLUDED.description,
 updated_at=CURRENT_TIMESTAMP;


INSERT INTO store_products
(product_id, product_name, category, sub_category, gender, primary_color, secondary_color,
 style, occasion, season, age_group, price, available_sizes, stock_quantity, image_path, description)
VALUES
('SR-M002','Olive Casual Shirt','Shirt','Casual Shirt','Male','Olive','White','Casual','Casual','All Season','18-35',799,'{M,L,XL}',9,'/products/SR-M002.jpg','Olive casual shirt for relaxed everyday wear.')
ON CONFLICT (product_id) DO UPDATE SET
 product_name=EXCLUDED.product_name,
 category=EXCLUDED.category,
 sub_category=EXCLUDED.sub_category,
 gender=EXCLUDED.gender,
 primary_color=EXCLUDED.primary_color,
 secondary_color=EXCLUDED.secondary_color,
 style=EXCLUDED.style,
 occasion=EXCLUDED.occasion,
 season=EXCLUDED.season,
 age_group=EXCLUDED.age_group,
 price=EXCLUDED.price,
 available_sizes=EXCLUDED.available_sizes,
 stock_quantity=EXCLUDED.stock_quantity,
 image_path=EXCLUDED.image_path,
 description=EXCLUDED.description,
 updated_at=CURRENT_TIMESTAMP;


INSERT INTO store_products
(product_id, product_name, category, sub_category, gender, primary_color, secondary_color,
 style, occasion, season, age_group, price, available_sizes, stock_quantity, image_path, description)
VALUES
('SR-M003','Black Formal Shirt','Shirt','Formal Shirt','Male','Black','None','Formal','Formal','All Season','20-45',999,'{M,L,XL,XXL}',6,'/products/SR-M003.jpg','Classic black formal shirt for professional occasions.')
ON CONFLICT (product_id) DO UPDATE SET
 product_name=EXCLUDED.product_name,
 category=EXCLUDED.category,
 sub_category=EXCLUDED.sub_category,
 gender=EXCLUDED.gender,
 primary_color=EXCLUDED.primary_color,
 secondary_color=EXCLUDED.secondary_color,
 style=EXCLUDED.style,
 occasion=EXCLUDED.occasion,
 season=EXCLUDED.season,
 age_group=EXCLUDED.age_group,
 price=EXCLUDED.price,
 available_sizes=EXCLUDED.available_sizes,
 stock_quantity=EXCLUDED.stock_quantity,
 image_path=EXCLUDED.image_path,
 description=EXCLUDED.description,
 updated_at=CURRENT_TIMESTAMP;


INSERT INTO store_products
(product_id, product_name, category, sub_category, gender, primary_color, secondary_color,
 style, occasion, season, age_group, price, available_sizes, stock_quantity, image_path, description)
VALUES
('SR-M004','Burgundy Polo','Top','Polo','Male','Burgundy','Black','Smart Casual','Casual','Autumn/Winter','18-35',749,'{M,L,XL}',10,'/products/SR-M004.jpg','Burgundy polo for a polished casual outfit.')
ON CONFLICT (product_id) DO UPDATE SET
 product_name=EXCLUDED.product_name,
 category=EXCLUDED.category,
 sub_category=EXCLUDED.sub_category,
 gender=EXCLUDED.gender,
 primary_color=EXCLUDED.primary_color,
 secondary_color=EXCLUDED.secondary_color,
 style=EXCLUDED.style,
 occasion=EXCLUDED.occasion,
 season=EXCLUDED.season,
 age_group=EXCLUDED.age_group,
 price=EXCLUDED.price,
 available_sizes=EXCLUDED.available_sizes,
 stock_quantity=EXCLUDED.stock_quantity,
 image_path=EXCLUDED.image_path,
 description=EXCLUDED.description,
 updated_at=CURRENT_TIMESTAMP;


INSERT INTO store_products
(product_id, product_name, category, sub_category, gender, primary_color, secondary_color,
 style, occasion, season, age_group, price, available_sizes, stock_quantity, image_path, description)
VALUES
('SR-M005','Beige Chinos','Bottom','Chinos','Male','Beige','Brown','Smart Casual','Casual','All Season','18-40',999,'{30,32,34,36,38}',13,'/products/SR-M005.jpg','Versatile beige chinos for shirts and polos.')
ON CONFLICT (product_id) DO UPDATE SET
 product_name=EXCLUDED.product_name,
 category=EXCLUDED.category,
 sub_category=EXCLUDED.sub_category,
 gender=EXCLUDED.gender,
 primary_color=EXCLUDED.primary_color,
 secondary_color=EXCLUDED.secondary_color,
 style=EXCLUDED.style,
 occasion=EXCLUDED.occasion,
 season=EXCLUDED.season,
 age_group=EXCLUDED.age_group,
 price=EXCLUDED.price,
 available_sizes=EXCLUDED.available_sizes,
 stock_quantity=EXCLUDED.stock_quantity,
 image_path=EXCLUDED.image_path,
 description=EXCLUDED.description,
 updated_at=CURRENT_TIMESTAMP;


INSERT INTO store_products
(product_id, product_name, category, sub_category, gender, primary_color, secondary_color,
 style, occasion, season, age_group, price, available_sizes, stock_quantity, image_path, description)
VALUES
('SR-M006','Charcoal Trousers','Bottom','Trousers','Male','Charcoal','Black','Formal','Formal','All Season','20-45',1199,'{30,32,34,36,38}',8,'/products/SR-M006.jpg','Charcoal trousers for formal and office looks.')
ON CONFLICT (product_id) DO UPDATE SET
 product_name=EXCLUDED.product_name,
 category=EXCLUDED.category,
 sub_category=EXCLUDED.sub_category,
 gender=EXCLUDED.gender,
 primary_color=EXCLUDED.primary_color,
 secondary_color=EXCLUDED.secondary_color,
 style=EXCLUDED.style,
 occasion=EXCLUDED.occasion,
 season=EXCLUDED.season,
 age_group=EXCLUDED.age_group,
 price=EXCLUDED.price,
 available_sizes=EXCLUDED.available_sizes,
 stock_quantity=EXCLUDED.stock_quantity,
 image_path=EXCLUDED.image_path,
 description=EXCLUDED.description,
 updated_at=CURRENT_TIMESTAMP;


INSERT INTO store_products
(product_id, product_name, category, sub_category, gender, primary_color, secondary_color,
 style, occasion, season, age_group, price, available_sizes, stock_quantity, image_path, description)
VALUES
('SR-U001','Classic White Sneakers','Footwear','Sneakers','Unisex','White','Grey','Casual','Casual','All Season','All',1299,'{6,7,8,9,10}',15,'/products/SR-U001.jpg','Clean white sneakers that complete casual looks.')
ON CONFLICT (product_id) DO UPDATE SET
 product_name=EXCLUDED.product_name,
 category=EXCLUDED.category,
 sub_category=EXCLUDED.sub_category,
 gender=EXCLUDED.gender,
 primary_color=EXCLUDED.primary_color,
 secondary_color=EXCLUDED.secondary_color,
 style=EXCLUDED.style,
 occasion=EXCLUDED.occasion,
 season=EXCLUDED.season,
 age_group=EXCLUDED.age_group,
 price=EXCLUDED.price,
 available_sizes=EXCLUDED.available_sizes,
 stock_quantity=EXCLUDED.stock_quantity,
 image_path=EXCLUDED.image_path,
 description=EXCLUDED.description,
 updated_at=CURRENT_TIMESTAMP;


INSERT INTO store_products
(product_id, product_name, category, sub_category, gender, primary_color, secondary_color,
 style, occasion, season, age_group, price, available_sizes, stock_quantity, image_path, description)
VALUES
('SR-U002','Gold Statement Earrings','Accessory','Earrings','Female','Gold','None','Statement','Party','All Season','18-40',399,'{One Size}',20,'/products/SR-U002.jpg','Gold statement earrings for party and evening styling.')
ON CONFLICT (product_id) DO UPDATE SET
 product_name=EXCLUDED.product_name,
 category=EXCLUDED.category,
 sub_category=EXCLUDED.sub_category,
 gender=EXCLUDED.gender,
 primary_color=EXCLUDED.primary_color,
 secondary_color=EXCLUDED.secondary_color,
 style=EXCLUDED.style,
 occasion=EXCLUDED.occasion,
 season=EXCLUDED.season,
 age_group=EXCLUDED.age_group,
 price=EXCLUDED.price,
 available_sizes=EXCLUDED.available_sizes,
 stock_quantity=EXCLUDED.stock_quantity,
 image_path=EXCLUDED.image_path,
 description=EXCLUDED.description,
 updated_at=CURRENT_TIMESTAMP;

